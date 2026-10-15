#!/usr/bin/env python3
"""Banc d'essai de modèles Ollama.

Mesures par modèle :
  - temps de chargement du modèle (démarrage à froid) ;
  - TTFT (Time To First Token), mesuré côté client ;
  - débit de génération et de traitement du prompt (tokens/s, chiffres d'Ollama) ;
  - empreinte mémoire du modèle (RAM / VRAM, d'après /api/ps) et pic de RAM du conteneur ;
  - charge CPU (système et conteneur) et GPU (si nvidia-smi est disponible).

Usage (sur la VM, Ollama lancé avec docker compose) :
  apt install -y python3-psutil
  python3 bench.py --quick                       # essai rapide : 1 passe, 128 tokens
  python3 bench.py                               # 3 modèles par défaut, 3 passes
  python3 bench.py -m llama3.2:3b qwen2.5:7b -r 5

Résultats dans results/<date>/ : raw.csv, summary.csv, summary_by_prompt.csv,
summary.md (tableaux pour la documentation), env.json et answers/ (réponses générées).
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

try:
    import psutil
except ImportError:
    sys.exit("Module psutil manquant. Installer avec :  apt install -y python3-psutil")

DEFAULT_MODELS = ["llama3.1:8b", "mistral:7b-instruct", "phi3:mini"]
HERE = Path(__file__).resolve().parent
GIB = 1024 ** 3

RAW_FIELDS = [
    "model", "prompt_id", "run", "ttft_s", "total_s", "prompt_tokens", "prompt_eval_s",
    "prompt_tps", "output_tokens", "eval_s", "gen_tps", "load_s", "cpu_avg_pct",
    "cpu_max_pct", "container_cpu_max_cores", "sys_ram_max_gb", "container_mem_max_gb",
    "gpu_util_max_pct", "gpu_mem_max_gb", "error",
]


# --------------------------------------------------------------------------- API Ollama

def api(host: str, path: str, payload: dict | None = None, timeout: float = 900) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        host + path, data=data, method="POST" if data is not None else "GET",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:  # Ollama renvoie le détail de l'erreur dans le corps
        raise RuntimeError(f"HTTP {exc.code} sur {path} : {exc.read().decode(errors='replace')}") from exc


def norm(model: str) -> str:
    return model if ":" in model else model + ":latest"


def stream_generate(host: str, payload: dict, timeout: float):
    """Envoie une génération en streaming. Retourne (ttft, durée totale, texte, réponse finale)."""
    payload = dict(payload, stream=True)
    req = urllib.request.Request(
        host + "/api/generate", data=json.dumps(payload).encode(), method="POST",
        headers={"Content-Type": "application/json"},
    )
    t0 = time.perf_counter()
    ttft = None
    parts: list[str] = []
    final: dict = {}
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} : {exc.read().decode(errors='replace')}") from exc
    with resp:
        for line in resp:
            if not line.strip():
                continue
            chunk = json.loads(line)
            if "error" in chunk:
                raise RuntimeError(chunk["error"])
            # Premier token visible : réponse ou, pour un modèle "thinking", raisonnement
            if ttft is None and (chunk.get("response") or chunk.get("thinking")):
                ttft = time.perf_counter() - t0
            parts.append(chunk.get("response", ""))
            if chunk.get("done"):
                final = chunk
                break
    return ttft, time.perf_counter() - t0, "".join(parts), final


def loaded_models(host: str) -> list[dict]:
    return api(host, "/api/ps", timeout=30).get("models", [])


def unload_all(host: str, wait_s: float = 60) -> None:
    for m in loaded_models(host):
        api(host, "/api/generate", {"model": m["name"], "keep_alive": 0}, timeout=120)
    deadline = time.time() + wait_s
    while loaded_models(host) and time.time() < deadline:
        time.sleep(1)


# --------------------------------------------------------------------------- Mesures système

def nvidia_sample() -> tuple[float, float] | None:
    """(utilisation GPU max en %, mémoire GPU utilisée totale en Go) via nvidia-smi."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    utils, mems = [], []
    for row in out.strip().splitlines():
        u, m = (x.strip() for x in row.split(","))
        utils.append(float(u))
        mems.append(float(m) / 1024)  # Mio -> Gio
    return (max(utils), sum(mems)) if utils else None


_UNITS = {"b": 1, "kb": 1e3, "mb": 1e6, "gb": 1e9, "tb": 1e12,
          "kib": 1024, "mib": 1024 ** 2, "gib": 1024 ** 3, "tib": 1024 ** 4}


def parse_size(text: str) -> float:
    m = re.match(r"\s*([\d.]+)\s*([a-zA-Z]+)", text)
    if not m:
        return 0.0
    return float(m.group(1)) * _UNITS.get(m.group(2).lower(), 1)


def docker_stats(container: str) -> tuple[float, float] | None:
    """(CPU du conteneur en nombre de cœurs, mémoire du conteneur en Go) via docker stats."""
    try:
        out = subprocess.run(
            ["docker", "stats", "--no-stream", "--format", "{{json .}}", container],
            capture_output=True, text=True, timeout=15, check=True,
        ).stdout
        data = json.loads(out.strip().splitlines()[0])
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError, IndexError):
        return None
    cpu_cores = float(data.get("CPUPerc", "0%").rstrip("%") or 0) / 100
    mem_gb = parse_size(data.get("MemUsage", "0B").split("/")[0]) / GIB
    return cpu_cores, mem_gb


class Sampler:
    """Échantillonne CPU/RAM/GPU pendant une génération (thread de fond)."""

    def __init__(self, interval: float, container: str | None, gpu: bool):
        self.interval = interval
        self.container = container
        self.gpu = gpu
        self._stop = threading.Event()
        self.cpu: list[float] = []
        self.ram: list[float] = []
        self.gpu_util: list[float] = []
        self.gpu_mem: list[float] = []
        self.ct_cpu: list[float] = []
        self.ct_mem: list[float] = []
        self._threads: list[threading.Thread] = []

    def __enter__(self):
        psutil.cpu_percent(None)  # initialise la mesure
        self._threads = [threading.Thread(target=self._fast_loop, daemon=True)]
        if self.container:
            self._threads.append(threading.Thread(target=self._docker_loop, daemon=True))
        for t in self._threads:
            t.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        for t in self._threads:
            t.join(timeout=20)
        # Dernier point CPU pour les générations très courtes
        if not self.cpu:
            self.cpu.append(psutil.cpu_percent(None))
            self.ram.append(psutil.virtual_memory().used / GIB)

    def _fast_loop(self):
        while not self._stop.wait(self.interval):
            self.cpu.append(psutil.cpu_percent(None))
            self.ram.append(psutil.virtual_memory().used / GIB)
            if self.gpu:
                g = nvidia_sample()
                if g:
                    self.gpu_util.append(g[0])
                    self.gpu_mem.append(g[1])

    def _docker_loop(self):
        while not self._stop.is_set():
            s = docker_stats(self.container)
            if s:
                self.ct_cpu.append(s[0])
                self.ct_mem.append(s[1])
            else:
                self._stop.wait(self.interval)

    def summary(self) -> dict:
        def mx(v):
            return round(max(v), 2) if v else None
        return {
            "cpu_avg_pct": round(statistics.fmean(self.cpu), 1) if self.cpu else None,
            "cpu_max_pct": mx(self.cpu),
            "container_cpu_max_cores": mx(self.ct_cpu),
            "sys_ram_max_gb": mx(self.ram),
            "container_mem_max_gb": mx(self.ct_mem),
            "gpu_util_max_pct": mx(self.gpu_util),
            "gpu_mem_max_gb": mx(self.gpu_mem),
        }


# --------------------------------------------------------------------------- Environnement

def environment(host: str, args, gpu: bool) -> dict:
    cpu_model = "inconnu"
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu_model = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    os_name = "inconnu"
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("PRETTY_NAME="):
                os_name = line.split("=", 1)[1].strip('"')
    except OSError:
        pass
    gpus = "aucun"
    if gpu:
        try:
            gpus = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                capture_output=True, text=True, timeout=5, check=True,
            ).stdout.strip().replace("\n", " ; ")
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        version = api(host, "/api/version", timeout=10).get("version", "?")
    except (urllib.error.URLError, OSError):
        version = "?"
    return {
        "date": datetime.now().isoformat(timespec="seconds"),
        "os": os_name,
        "cpu": cpu_model,
        "vcpu": psutil.cpu_count(logical=True),
        "ram_total_gb": round(psutil.virtual_memory().total / GIB, 1),
        "gpu": gpus,
        "ollama_version": version,
        "models": args.models,
        "runs": args.runs,
        "max_tokens": args.max_tokens,
        "num_ctx": args.ctx,
        "temperature": 0,
        "seed": 42,
    }


# --------------------------------------------------------------------------- Benchmark

def ensure_models(host: str, models: list[str], pull: bool) -> list[str]:
    available = {m["name"] for m in api(host, "/api/tags", timeout=30).get("models", [])}
    ready = []
    for m in models:
        if norm(m) in available:
            ready.append(m)
        elif pull:
            print(f"   téléchargement de {m}...", flush=True)
            api(host, "/api/pull", {"model": m, "stream": False}, timeout=7200)
            ready.append(m)
        else:
            print(f"!! {m} absent : docker compose exec ollama ollama pull {m}  (ou relancer avec --pull)")
    return ready


def bench_model(host, model, prompts, args, gpu, container, writer, raw_file, out_dir,
                rows: list[dict]) -> None:
    """Mesure un modèle ; chaque passe est ajoutée à `rows` et écrite aussitôt dans raw.csv."""
    options = {"temperature": 0, "seed": 42, "num_predict": args.max_tokens, "num_ctx": args.ctx}

    print(f"\n=== {model} ===", flush=True)
    unload_all(host)
    time.sleep(2)
    ram_before = psutil.virtual_memory().used / GIB

    # Chargement à froid (prompt vide = chargement seul)
    t0 = time.perf_counter()
    api(host, "/api/generate", {"model": model, "keep_alive": "30m", "options": options},
        timeout=args.timeout)
    load_s = time.perf_counter() - t0
    ram_after = psutil.virtual_memory().used / GIB

    ps = next((m for m in loaded_models(host) if norm(m.get("name", "")) == norm(model)), {})
    size_gb = ps.get("size", 0) / GIB
    vram_gb = ps.get("size_vram", 0) / GIB
    gpu_share = round(100 * vram_gb / size_gb) if size_gb else 0
    print(f"   chargé en {load_s:.1f} s · mémoire modèle {size_gb:.2f} Go "
          f"({gpu_share}% GPU / {100 - gpu_share}% CPU) · RAM {ram_after - ram_before:+.2f} Go")

    # Échauffement (non mesuré)
    stream_generate(host, {"model": model, "prompt": "Bonjour", "keep_alive": "30m",
                           "options": dict(options, num_predict=8)}, args.timeout)

    answers_dir = out_dir / "answers"
    answers_dir.mkdir(exist_ok=True)
    safe = re.sub(r"[^\w.-]", "_", model)

    for run in range(1, args.runs + 1):
        for p in prompts:
            row = {"model": model, "prompt_id": p["id"], "run": run, "error": ""}
            try:
                with Sampler(args.interval, container, gpu) as s:
                    ttft, total, text, final = stream_generate(
                        host, {"model": model, "prompt": p["prompt"], "keep_alive": "30m",
                               "options": options}, args.timeout)
                ns = 1e9
                pe_s = final.get("prompt_eval_duration", 0) / ns
                ev_s = final.get("eval_duration", 0) / ns
                row.update({
                    "ttft_s": round(ttft, 3) if ttft is not None else None,
                    "total_s": round(total, 3),
                    "prompt_tokens": final.get("prompt_eval_count", 0),
                    "prompt_eval_s": round(pe_s, 3),
                    "prompt_tps": round(final.get("prompt_eval_count", 0) / pe_s, 1) if pe_s else None,
                    "output_tokens": final.get("eval_count", 0),
                    "eval_s": round(ev_s, 3),
                    "gen_tps": round(final.get("eval_count", 0) / ev_s, 2) if ev_s else None,
                    "load_s": round(final.get("load_duration", 0) / ns, 3),
                    **s.summary(),
                })
                if run == 1:
                    (answers_dir / f"{safe}__{p['id']}.txt").write_text(text, encoding="utf-8")
                print(f"   passe {run}/{args.runs} {p['id']:<13} TTFT {row['ttft_s']} s · "
                      f"{row['gen_tps']} tok/s · {row['output_tokens']} tokens · "
                      f"CPU moy. {row['cpu_avg_pct']} %", flush=True)
            except (urllib.error.URLError, OSError, RuntimeError, json.JSONDecodeError) as exc:
                row["error"] = str(exc)
                print(f"   passe {run}/{args.runs} {p['id']:<13} ERREUR : {exc}", flush=True)
            row.update({"model_mem_gb": round(size_gb, 2), "vram_gb": round(vram_gb, 2),
                        "gpu_share_pct": gpu_share, "cold_load_s": round(load_s, 2)})
            writer.writerow({k: row.get(k) for k in RAW_FIELDS})
            raw_file.flush()
            rows.append(row)

    unload_all(host)


# --------------------------------------------------------------------------- Synthèse

def med(rows, key):
    vals = [r[key] for r in rows if r.get(key) is not None and not r.get("error")]
    return round(statistics.median(vals), 2) if vals else None


def mx(rows, key):
    vals = [r[key] for r in rows if r.get(key) is not None and not r.get("error")]
    return round(max(vals), 2) if vals else None


def mean(rows, key):
    vals = [r[key] for r in rows if r.get(key) is not None and not r.get("error")]
    return round(statistics.fmean(vals), 1) if vals else None


def summarize(all_rows: list[dict], prompts: list[dict], env: dict, out_dir: Path) -> None:
    models = list(dict.fromkeys(r["model"] for r in all_rows))
    summary = []
    for m in models:
        rows = [r for r in all_rows if r["model"] == m]
        summary.append({
            "model": m,
            "cold_load_s": rows[0].get("cold_load_s"),
            "ttft_median_s": med(rows, "ttft_s"),
            "gen_tps_median": med(rows, "gen_tps"),
            "prompt_tps_median": med(rows, "prompt_tps"),
            "total_median_s": med(rows, "total_s"),
            "model_mem_gb": rows[0].get("model_mem_gb"),
            "vram_gb": rows[0].get("vram_gb"),
            "gpu_share_pct": rows[0].get("gpu_share_pct"),
            "container_mem_max_gb": mx(rows, "container_mem_max_gb"),
            "cpu_avg_pct": mean(rows, "cpu_avg_pct"),
            "cpu_max_pct": mx(rows, "cpu_max_pct"),
            "container_cpu_max_cores": mx(rows, "container_cpu_max_cores"),
            "gpu_util_max_pct": mx(rows, "gpu_util_max_pct"),
            "runs_ok": sum(1 for r in rows if not r.get("error")),
            "runs_error": sum(1 for r in rows if r.get("error")),
        })
    by_prompt = []
    for m in models:
        for p in prompts:
            rows = [r for r in all_rows if r["model"] == m and r["prompt_id"] == p["id"]]
            if rows:
                by_prompt.append({
                    "model": m, "prompt_id": p["id"],
                    "prompt_tokens": med(rows, "prompt_tokens"),
                    "ttft_median_s": med(rows, "ttft_s"),
                    "gen_tps_median": med(rows, "gen_tps"),
                    "output_tokens_median": med(rows, "output_tokens"),
                    "total_median_s": med(rows, "total_s"),
                })

    for name, data in (("summary.csv", summary), ("summary_by_prompt.csv", by_prompt)):
        if data:
            with open(out_dir / name, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(data[0]))
                w.writeheader()
                w.writerows(data)

    def fmt(v, suffix=""):
        return "–" if v is None else f"{v}{suffix}"

    lines = [
        f"# Benchmark des modèles — {env['date'][:16].replace('T', ' ')}",
        "",
        f"- **Machine :** {env['os']}, {env['cpu']}, {env['vcpu']} vCPU, "
        f"{env['ram_total_gb']} Go de RAM, GPU : {env['gpu']}",
        f"- **Ollama :** {env['ollama_version']}",
        f"- **Protocole :** {len(prompts)} prompts × {env['runs']} passes par modèle, "
        f"{env['max_tokens']} tokens max, contexte {env['num_ctx']}, température 0, seed 42. "
        "Valeurs médianes sauf indication contraire.",
        "",
        "## Synthèse par modèle",
        "",
        "| Modèle | Chargement à froid (s) | TTFT (s) | Génération (tok/s) | Traitement prompt (tok/s) "
        "| Mémoire modèle (Go) | Part GPU | RAM conteneur max (Go) | CPU moyen / max (%) "
        "| CPU conteneur max (cœurs) | GPU max (%) |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in summary:
        lines.append(
            f"| {s['model']} | {fmt(s['cold_load_s'])} | {fmt(s['ttft_median_s'])} "
            f"| {fmt(s['gen_tps_median'])} | {fmt(s['prompt_tps_median'])} "
            f"| {fmt(s['model_mem_gb'])} | {fmt(s['gpu_share_pct'], ' %')} "
            f"| {fmt(s['container_mem_max_gb'])} | {fmt(s['cpu_avg_pct'])} / {fmt(s['cpu_max_pct'])} "
            f"| {fmt(s['container_cpu_max_cores'])} | {fmt(s['gpu_util_max_pct'])} |"
        )
    lines += [
        "",
        "## Détail par type de prompt",
        "",
        "| Modèle | Prompt | Tokens en entrée | TTFT (s) | Génération (tok/s) | Tokens générés | Durée totale (s) |",
        "|---|---|---|---|---|---|---|",
    ]
    for b in by_prompt:
        lines.append(
            f"| {b['model']} | {b['prompt_id']} | {fmt(b['prompt_tokens'])} | {fmt(b['ttft_median_s'])} "
            f"| {fmt(b['gen_tps_median'])} | {fmt(b['output_tokens_median'])} | {fmt(b['total_median_s'])} |"
        )
    errors = sum(s["runs_error"] for s in summary)
    lines += [
        "",
        "## Définition des mesures",
        "",
        "- **Chargement à froid :** temps pour charger le modèle en mémoire, mesuré côté client.",
        "- **TTFT :** délai entre l'envoi de la requête et la réception du premier token, côté client.",
        "- **Génération :** tokens générés / durée de génération (`eval_count / eval_duration` d'Ollama).",
        "- **Traitement prompt :** tokens du prompt / durée de leur traitement (`prompt_eval_count / prompt_eval_duration`).",
        "- **Mémoire modèle / part GPU :** taille du modèle chargé et part en VRAM, d'après `/api/ps` (`ollama ps`).",
        "- **RAM conteneur max :** pic de mémoire du conteneur `ollama` pendant les générations (`docker stats`).",
        "- **CPU :** charge moyenne et maximale de la VM (tous cœurs) ; CPU conteneur en nombre de cœurs occupés.",
        "- **GPU :** utilisation maximale relevée par `nvidia-smi` (– si pas de GPU).",
    ]
    if errors:
        lines += ["", f"**Attention :** {errors} passe(s) en erreur, voir raw.csv."]
    (out_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- Main

def main() -> None:
    ap = argparse.ArgumentParser(description="Benchmark de modèles Ollama (TTFT, tokens/s, RAM/VRAM, CPU/GPU)")
    ap.add_argument("-m", "--models", nargs="+", default=DEFAULT_MODELS, help="modèles à évaluer")
    ap.add_argument("-r", "--runs", type=int, default=3, help="passes par prompt (défaut 3)")
    ap.add_argument("--max-tokens", type=int, default=256, help="tokens générés max (défaut 256)")
    ap.add_argument("--ctx", type=int, default=4096, help="taille de contexte num_ctx (défaut 4096)")
    ap.add_argument("--prompts", type=Path, default=HERE / "prompts.json")
    ap.add_argument("--host", default="http://localhost:11434", help="URL de l'API Ollama")
    ap.add_argument("--container", default="ollama", help="conteneur à surveiller ('' pour désactiver)")
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--interval", type=float, default=0.5, help="période d'échantillonnage CPU/GPU (s)")
    ap.add_argument("--timeout", type=float, default=900, help="délai max par requête (s)")
    ap.add_argument("--pull", action="store_true", help="télécharger les modèles absents")
    ap.add_argument("--quick", action="store_true", help="essai rapide : 1 passe, 128 tokens")
    args = ap.parse_args()
    if args.quick:
        args.runs, args.max_tokens = 1, 128
    args.host = args.host.rstrip("/")
    if "://" not in args.host:
        args.host = "http://" + args.host

    try:
        api(args.host, "/api/version", timeout=10)
    except (urllib.error.URLError, OSError) as exc:
        sys.exit(f"Ollama injoignable sur {args.host} ({exc}). Lancer : docker compose up -d")

    prompts = json.loads(args.prompts.read_text(encoding="utf-8"))
    gpu = shutil.which("nvidia-smi") is not None and nvidia_sample() is not None
    container = args.container or None
    if container and (shutil.which("docker") is None or docker_stats(container) is None):
        print(f"!! docker stats indisponible pour '{container}' : mesure mémoire/CPU du conteneur désactivée "
              "(lancer en root ou ajouter l'utilisateur au groupe docker)")
        container = None

    args.models = ensure_models(args.host, args.models, args.pull)
    if not args.models:
        sys.exit("Aucun modèle disponible.")

    out_dir = args.out / datetime.now().strftime("%Y-%m-%d_%H-%M")
    out_dir.mkdir(parents=True, exist_ok=True)
    env = environment(args.host, args, gpu)
    (out_dir / "env.json").write_text(json.dumps(env, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Machine : {env['cpu']} · {env['vcpu']} vCPU · {env['ram_total_gb']} Go · GPU : {env['gpu']}")
    print(f"Ollama {env['ollama_version']} · modèles : {', '.join(args.models)} · "
          f"{args.runs} passe(s) × {len(prompts)} prompts · résultats : {out_dir}")

    all_rows: list[dict] = []
    with open(out_dir / "raw.csv", "w", newline="", encoding="utf-8") as raw:
        writer = csv.DictWriter(raw, fieldnames=RAW_FIELDS)
        writer.writeheader()
        try:
            for model in args.models:
                try:
                    bench_model(args.host, model, prompts, args, gpu, container,
                                writer, raw, out_dir, all_rows)
                except (urllib.error.URLError, OSError, RuntimeError) as exc:
                    print(f"!! {model} ignoré : {exc}")
        except KeyboardInterrupt:
            print("\nInterrompu : synthèse des passes déjà réalisées.")

    if all_rows:
        summarize(all_rows, prompts, env, out_dir)
        print(f"\nSynthèse : {out_dir / 'summary.md'}")
        print((out_dir / "summary.md").read_text(encoding="utf-8").split("## Détail")[0])


if __name__ == "__main__":
    main()

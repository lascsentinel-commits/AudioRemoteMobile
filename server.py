#!/usr/bin/env python3
"""
AudioRemoteMobile - Control de Audio, Terminal y Multimedia Antigravity Pro
Puerto: 38088
Novedades:
1. Selector de salida inmediato abajo del reproductor (📱 Celular, 💻 Laptop, 🎧 Ambos).
2. Botones de conversión a voz bajo demanda con dos motores: 🌐 Edge TTS (Nube) y ⚡ Piper (Local).
3. Selector de programación para futuras respuestas en el panel de envío.
4. Multimedia: audios grabados por micrófono, imágenes y documentos.
5. Auto-actualización automática (Live Polling) y navegación de historial.
6. Rotación inteligente de memoria (máx 3 audios en caché).
"""
import http.server
import socketserver
import json
import subprocess
import os
import sys
import re
import urllib.parse
import time
import base64
import threading

PORT = 38088
BASE_DIR = "/home/dhamit/Documentos/MYCreIAtedAPPs/AudioRemoteMobile"
UPLOADS_DIR = os.path.join(BASE_DIR, "uploads")
AUDIO_UPLOADS = os.path.join(UPLOADS_DIR, "audios")
IMAGE_UPLOADS = os.path.join(UPLOADS_DIR, "images")
DOC_UPLOADS = os.path.join(UPLOADS_DIR, "docs")
CACHE_AUDIOS = "/tmp/di_cache_audios"

for d in [AUDIO_UPLOADS, IMAGE_UPLOADS, DOC_UPLOADS, CACHE_AUDIOS]:
    os.makedirs(d, exist_ok=True)

PRESET_FILE = "/tmp/audio_preset.json"
PID_FILE = "/tmp/vlc_di_pids.txt"
LATEST_TEXT_FILE = "/tmp/di_latest_text.txt"
LATEST_FULL_MD_FILE = "/tmp/di_latest_full_response.md"
LATEST_AUDIO_FILE = "/tmp/di_latest_response.wav"
MOBILE_MESSAGES_FILE = "/tmp/user_mobile_messages.txt"
RESPONSES_HISTORY_FILE = "/tmp/di_responses_history.json"
CONFIG_FILE = "/tmp/mobile_config.json"

PIPER_BIN = "/home/dhamit/piper/piper/piper"
PIPER_MODEL = "/home/dhamit/piper/es_ES-sharvard-medium.onnx"

# Importar helper de música mpv
sys.path.insert(0, "/home/dhamit")
try:
    import reproducir_musica
except ImportError:
    reproducir_musica = None

def notify_laptop(title, body):
    try:
        env = os.environ.copy()
        env["DISPLAY"] = ":0.0"
        subprocess.run(["notify-send", "-a", "Antigravity Mobile Hub", "-u", "normal", title, body], env=env, timeout=3)
    except Exception:
        pass

def load_mobile_config():
    default = {"audio_target": "both", "auto_play_mobile": False}
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return {**default, **json.load(f)}
        except Exception:
            pass
    return default

def save_mobile_config(cfg):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
    except Exception:
        pass

def load_preset_config():
    default = {"preset": "calle", "target_di": 100, "target_music": 18}
    if os.path.exists(PRESET_FILE):
        try:
            with open(PRESET_FILE, "r", encoding="utf-8") as f:
                return {**default, **json.load(f)}
        except Exception:
            pass
    return default

def save_preset_config(cfg):
    try:
        with open(PRESET_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
    except Exception:
        pass

# ==============================================================================
# MONITOR DE ESTADO EN VIVO DE ANTIGRAVITY (WORKING / IDLE) Y ÚLTIMAS 3 ACCIONES
# ==============================================================================
AGENT_STATUS_FILE = "/tmp/agy_agent_status.json"

def get_agent_status():
    default = {
        "state": "IDLE",
        "current_task": "Esperando instrucciones",
        "updated_at": time.strftime("%H:%M:%S"),
        "recent_actions": [
            {"time": time.strftime("%H:%M:%S"), "action": "Sistema en espera", "status": "COMPLETED"}
        ]
    }
    if os.path.exists(AGENT_STATUS_FILE):
        try:
            with open(AGENT_STATUS_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                if isinstance(d, dict):
                    return {**default, **d}
        except Exception:
            pass
    return default

def set_agent_status(state, task=None, action_name=None, action_status="COMPLETED"):
    data = get_agent_status()
    data["state"] = state.upper()
    if task:
        data["current_task"] = task
    data["updated_at"] = time.strftime("%H:%M:%S")
    if action_name:
        new_act = {
            "time": time.strftime("%H:%M:%S"),
            "action": action_name,
            "status": action_status
        }
        data["recent_actions"].insert(0, new_act)
        data["recent_actions"] = data["recent_actions"][:3]
    try:
        with open(AGENT_STATUS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return data

# ==============================================================================
# GESTIÓN DE HISTORIAL DE RESPUESTAS Y ROTACIÓN DE MEMORIA
# ==============================================================================
def get_responses_history():
    if os.path.exists(RESPONSES_HISTORY_FILE):
        try:
            with open(RESPONSES_HISTORY_FILE, "r", encoding="utf-8") as f:
                hist = json.load(f)
                if isinstance(hist, list) and len(hist) > 0:
                    return hist
        except Exception:
            pass
    
    current_md = ""
    if os.path.exists(LATEST_FULL_MD_FILE):
        try:
            with open(LATEST_FULL_MD_FILE, "r", encoding="utf-8") as f:
                current_md = f.read()
        except Exception:
            pass
    if not current_md:
        current_md = "Sistema Antigravity Hub activo y conectado."
    
    initial = [{
        "id": 1,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "title": "Respuesta Inicial",
        "markdown": current_md,
        "text": current_md,
        "audio_file": LATEST_AUDIO_FILE if os.path.exists(LATEST_AUDIO_FILE) else None,
        "has_audio": os.path.exists(LATEST_AUDIO_FILE)
    }]
    save_responses_history(initial)
    return initial

def save_responses_history(hist):
    try:
        with open(RESPONSES_HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(hist, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def add_response_to_history(text, md_content=None, wav_source=None):
    hist = get_responses_history()
    next_id = (hist[-1]["id"] + 1) if hist else 1
    new_audio_dest = os.path.join(CACHE_AUDIOS, f"resp_{next_id}.wav")
    
    has_audio = False
    if wav_source and os.path.exists(wav_source):
        try:
            subprocess.run(["cp", "-f", wav_source, new_audio_dest], timeout=5)
            has_audio = True
        except Exception:
            pass

    entry = {
        "id": next_id,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "title": f"Respuesta #{next_id}",
        "markdown": md_content or text,
        "text": text,
        "audio_file": new_audio_dest if has_audio else None,
        "has_audio": has_audio
    }
    hist.append(entry)

    # Mantener max 3 audios en caché para ahorrar RAM y disco
    audio_count = 0
    for item in reversed(hist):
        if item.get("has_audio") and item.get("audio_file"):
            audio_count += 1
            if audio_count > 3:
                try:
                    if os.path.exists(item["audio_file"]):
                        os.remove(item["audio_file"])
                except Exception:
                    pass
                item["has_audio"] = False
                item["audio_file"] = None

    save_responses_history(hist)
    return entry

# ==============================================================================
# SÍNTESIS BAJO DEMANDA: EDGE TTS vs PIPER
# ==============================================================================
def synthesize_audio(text, dest_file, engine="edge"):
    clean_text = re.sub(r'#+\s*', '', text)
    clean_text = re.sub(r'[*_`]', '', clean_text)
    clean_text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', clean_text)
    clean_text = clean_text[:3500]

    if engine == "piper":
        env = os.environ.copy()
        env["LD_LIBRARY_PATH"] = os.path.dirname(PIPER_BIN)
        p = subprocess.Popen(
            [PIPER_BIN, "--model", PIPER_MODEL, "--output_file", dest_file],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env
        )
        p.communicate(clean_text.encode("utf-8"), timeout=25)
        return os.path.exists(dest_file) and os.path.getsize(dest_file) > 0
    else: # edge
        subprocess.run([
            "edge-tts", "--voice", "es-CO-SalomeNeural",
            f"--text={clean_text}",
            "--write-media", dest_file
        ], check=True, timeout=30)
        return os.path.exists(dest_file) and os.path.getsize(dest_file) > 0

def generate_audio_for_entry(entry_id, engine="edge"):
    hist = get_responses_history()
    for item in hist:
        if item["id"] == entry_id:
            dest = os.path.join(CACHE_AUDIOS, f"resp_{entry_id}.wav")
            ok = synthesize_audio(item["text"], dest, engine=engine)
            if ok:
                item["has_audio"] = True
                item["audio_file"] = dest
                save_responses_history(hist)
                # Actualizar también latest_response.wav si es el último
                if item["id"] == hist[-1]["id"]:
                    try:
                        subprocess.run(["cp", "-f", dest, LATEST_AUDIO_FILE], timeout=5)
                    except Exception:
                        pass
                return True, dest
            else:
                return False, "Error al sintetizar audio"
    return False, "ID no encontrado en el historial"

def play_audio_file_on_laptop(audio_path):
    if not os.path.exists(audio_path):
        return False, "Archivo no encontrado"
    try:
        out = subprocess.check_output([
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", audio_path
        ], stderr=subprocess.DEVNULL).decode().strip()
        dur = int(float(out))
    except Exception:
        dur = 20
    dur = max(3, dur)
    subprocess.Popen([
        "/home/dhamit/play_vlc_managed.sh", audio_path, str(dur)
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    notify_laptop("🔊 Audio en Laptop", f"Reproduciendo en VLC ({dur}s)")
    return True, f"Reproduciendo en laptop ({dur}s)"

def control_laptop_di(cmd):
    pids = []
    if os.path.exists(PID_FILE):
        try:
            with open(PID_FILE, "r") as f:
                for line in f:
                    p = line.strip()
                    if p and p.isdigit():
                        pids.append(int(p))
        except Exception:
            pass
    try:
        out = subprocess.check_output(["pgrep", "-f", "vlc.*(\\.wav|di_latest)"], stderr=subprocess.DEVNULL).decode().strip()
        for p in out.split():
            if p.isdigit() and int(p) not in pids:
                pids.append(int(p))
    except Exception:
        pass

    if cmd == "stop":
        for p in pids:
            try: os.kill(p, 9)
            except Exception: pass
        if os.path.exists(PID_FILE):
            try: os.remove(PID_FILE)
            except Exception: pass
        subprocess.run(["pkill", "-9", "-f", "vlc.*(\\.wav|di_latest)"], stderr=subprocess.DEVNULL)
        notify_laptop("⏹️ Audio IA", "Locución detenida")
        return {"status": "ok", "msg": "Audio de IA detenido por completo"}
    elif cmd == "pause":
        for p in pids:
            try: os.kill(p, 19) # SIGSTOP
            except Exception: pass
        notify_laptop("⏸️ Audio IA", "Locución pausada")
        return {"status": "ok", "msg": "Audio de IA pausado en laptop"}
    elif cmd == "resume":
        for p in pids:
            try: os.kill(p, 18) # SIGCONT
            except Exception: pass
        notify_laptop("▶️ Audio IA", "Locución reanudada")
        return {"status": "ok", "msg": "Audio de IA reanudado en laptop"}
    elif cmd == "toggle":
        is_paused = False
        if pids:
            try:
                with open(f"/proc/{pids[0]}/status") as f:
                    for line in f:
                        if line.startswith("State:"):
                            if "T" in line:
                                is_paused = True
                            break
            except Exception:
                pass
        target_cmd = "resume" if is_paused else "pause"
        return control_laptop_di(target_cmd)
    return {"status": "ok"}

def get_recent_prompts():
    mobile_prompts = []
    if os.path.exists(MOBILE_MESSAGES_FILE):
        try:
            with open(MOBILE_MESSAGES_FILE, "r", encoding="utf-8") as f:
                lines = [l.strip() for l in f if l.strip()]
                for l in reversed(lines):
                    m = re.match(r"\[([^\]]+)\]\s*(?:\[[^\]]+\]\s*)*(.+)", l)
                    if m:
                        ts, text = m.group(1), m.group(2)
                        if not any(p["text"] == text for p in mobile_prompts):
                            time_str = ts.split(" ")[-1] if " " in ts else ts
                            mobile_prompts.append({
                                "source": "📱 Celular",
                                "time": time_str,
                                "full_time": ts,
                                "text": text
                            })
                            if len(mobile_prompts) >= 2:
                                break
        except Exception:
            pass

    laptop_prompts = []
    conv_logs = "/home/dhamit/.gemini/antigravity-ide/brain/3687fed4-e433-48a5-8a5d-d71a12edbbdf/.system_generated/logs/transcript.jsonl"
    if os.path.exists(conv_logs):
        try:
            with open(conv_logs, "r", encoding="utf-8") as f:
                lines = f.readlines()
                for l in reversed(lines):
                    try:
                        obj = json.loads(l)
                        if obj.get("type") == "USER_INPUT" and obj.get("source") == "USER_EXPLICIT":
                            raw = obj.get("content", "")
                            m = re.search(r"<USER_REQUEST>(.*?)</USER_REQUEST>", raw, re.DOTALL)
                            text = m.group(1).strip() if m else raw.strip()
                            if text and not any(p["text"] == text for p in laptop_prompts):
                                ts = obj.get("created_at", "")
                                time_str = ts.split("T")[-1].replace("Z", "") if "T" in ts else ts
                                laptop_prompts.append({
                                    "source": "💻 Computador",
                                    "time": time_str,
                                    "full_time": ts,
                                    "text": text
                                })
                                if len(laptop_prompts) >= 2:
                                    break
                    except Exception:
                        pass
        except Exception:
            pass

    return {
        "mobile": mobile_prompts[:2],
        "laptop": laptop_prompts[:2]
    }

# ==============================================================================
# AUDIO STATUS & CONTROL
# ==============================================================================
def get_audio_status():
    master_vol = 100
    is_muted = False
    sink_name = "Altavoces / Bluetooth"
    
    try:
        out = subprocess.check_output(["pactl", "list", "sinks"], stderr=subprocess.DEVNULL).decode("utf-8", errors="ignore")
        vol_m = re.search(r"Volumen:.*?(\d+)%", out)
        if vol_m:
            master_vol = int(vol_m.group(1))
        if "Silenciado: sí" in out or "Silenciado: yes" in out:
            is_muted = True
        desc_m = re.search(r"Descripción:\s*([^\n]+)", out)
        if desc_m:
            sink_name = desc_m.group(1).strip()
    except Exception:
        pass

    music_status = {"running": False, "title": "Detenido", "volume": 18, "paused": True}
    if reproducir_musica:
        music_status = reproducir_musica.get_status()

    cfg = load_preset_config()
    di_vol = cfg.get("target_di", 100)

    try:
        inputs_out = subprocess.check_output(["pactl", "list", "sink-inputs"], stderr=subprocess.DEVNULL).decode("utf-8", errors="ignore")
        blocks = inputs_out.split("Entrada del destino #")
        for b in blocks[1:]:
            role_m = re.search(r'media\.role = \"([^\"]+)\"', b)
            vol_stream = re.search(r"Volumen:.*?(\d+)%", b)
            if role_m and role_m.group(1) in ("phone", "communication") and vol_stream:
                di_vol = int(vol_stream.group(1))
                break
    except Exception:
        pass

    mob_cfg = load_mobile_config()

    return {
        "master_volume": master_vol,
        "music_volume": music_status.get("volume", 18),
        "music_title": music_status.get("title", "Música"),
        "music_paused": music_status.get("paused", False),
        "music_running": music_status.get("running", False),
        "di_volume": di_vol,
        "is_muted": is_muted,
        "sink_name": sink_name,
        "preset": cfg.get("preset", "calle"),
        "audio_target": mob_cfg.get("audio_target", "both")
    }

def set_master_vol(vol):
    vol = max(0, min(170, int(vol)))
    subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{vol}%"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def set_di_volume(vol):
    vol = max(0, min(100, int(vol)))
    try:
        out = subprocess.check_output(["pactl", "list", "sink-inputs"], stderr=subprocess.DEVNULL).decode("utf-8", errors="ignore")
        blocks = out.split("Entrada del destino #")
        for b in blocks[1:]:
            input_id = b.split("\n")[0].strip()
            role_m = re.search(r'media\.role = \"([^\"]+)\"', b)
            if role_m and role_m.group(1) in ("phone", "communication"):
                subprocess.run(["pactl", "set-sink-input-volume", input_id, f"{vol}%"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass
    cfg = load_preset_config()
    cfg["target_di"] = vol
    save_preset_config(cfg)

def type_on_screen(text):
    env = os.environ.copy()
    env["DISPLAY"] = ":0.0"
    set_agent_status("WORKING", task="Inyectando prompt en pantalla", action_name=f"Escribiendo: {text[:28]}")
    try:
        out = subprocess.check_output(["xdotool", "search", "--onlyvisible", "--name", "Antigravity IDE"], env=env, stderr=subprocess.DEVNULL).decode().strip().split("\n")
        target_win = out[0] if out and out[0] else None
        if target_win:
            subprocess.run(["xdotool", "windowactivate", "--sync", target_win], env=env, timeout=3)
            time.sleep(0.2)
        
        p = subprocess.Popen(["xclip", "-selection", "clipboard"], stdin=subprocess.PIPE, env=env)
        try:
            p.communicate(text.encode("utf-8"), timeout=2)
        except Exception:
            p.kill()
        time.sleep(0.1)
        
        subprocess.run(["xdotool", "key", "--clearmodifiers", "ctrl+v"], env=env)
        time.sleep(0.15)
        subprocess.run(["xdotool", "key", "--clearmodifiers", "Return"], env=env)
        notify_laptop("📱 Móvil -> Laptop", f"Inyectado en pantalla: {text[:60]}")
        set_agent_status("WORKING", action_name="Enter presionado en IDE")
        return True, "Mensaje escrito y enviado en tu laptop."
    except Exception as e:
        try:
            subprocess.run(["xdotool", "type", "--delay", "20", text], env=env)
            subprocess.run(["xdotool", "key", "Return"], env=env)
            set_agent_status("WORKING", action_name="Tipeado con xdotool")
            return True, "Mensaje tipeado en pantalla."
        except Exception as e2:
            set_agent_status("IDLE", action_name=f"Fallo al escribir: {str(e2)[:25]}", action_status="ERROR")
            return False, f"Error al escribir en pantalla: {str(e2)}"

def run_agy_background_task(prompt, audio_target="both"):
    def worker():
        notify_laptop("📱 Móvil -> AGY Silencioso", f"Procesando: {prompt[:60]}...")
        set_agent_status("WORKING", task=f"AGY Silencioso: {prompt[:30]}", action_name="Iniciando tarea en 2do plano")
        try:
            res = subprocess.run(
                ["/home/dhamit/.local/bin/agy", "--continue", "--print", prompt],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=180,
                cwd="/home/dhamit/Documentos/MYCreIAtedAPPs"
            )
            reply = res.stdout.strip()
            if not reply and res.stderr:
                reply = f"Aviso de AGY: {res.stderr.strip()}"
            elif not reply:
                reply = "Instrucción ejecutada con éxito en Antigravity."
            
            with open(LATEST_TEXT_FILE, "w", encoding="utf-8") as f:
                f.write(reply)
            with open(LATEST_FULL_MD_FILE, "w", encoding="utf-8") as f:
                f.write(reply)

            set_agent_status("WORKING", action_name="Sintetizando locución Edge TTS")
            temp_wav = "/tmp/di_latest_response.wav"
            synthesize_audio(reply, temp_wav, engine="edge")
            
            # Guardar en historial con rotación de memoria
            add_response_to_history(reply, reply, temp_wav)

            # Reproducción según audio_target configurado
            if audio_target in ("laptop", "both"):
                subprocess.Popen(["/home/dhamit/habla.sh", LATEST_TEXT_FILE])
            
            notify_laptop("📱 AGY Respuesta Lista", f"Generada para: {prompt[:40]}")
            set_agent_status("IDLE", task="Respuesta generada", action_name="Respuesta y audio listos")
        except Exception as e:
            notify_laptop("📱 Error AGY", str(e))
            set_agent_status("IDLE", task="Error en ejecución", action_name=f"Error AGY: {str(e)[:25]}", action_status="ERROR")

    t = threading.Thread(target=worker, daemon=True)
    t.start()

# ==============================================================================
# HTML & JS INTERFAZ MÓVIL PROFESIONAL (SAMSUNG GALAXY A21s)
# ==============================================================================
HTML_MOBILE = """<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
    <title>Antigravity Hub Móvil Pro</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet">
    <style>
        :root {
            --bg-base: #06080d;
            --bg-card: rgba(16, 22, 34, 0.88);
            --bg-inner: #090d16;
            --border: rgba(255, 255, 255, 0.08);
            --accent-cyan: #38bdf8;
            --accent-purple: #a855f7;
            --accent-amber: #f59e0b;
            --accent-emerald: #10b981;
            --accent-rose: #f43f5e;
            --text-main: #f8fafc;
            --text-muted: #94a3b8;
        }

        * { box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: transparent; }

        body {
            background-color: var(--bg-base);
            background-image: radial-gradient(circle at 50% 0%, rgba(56, 189, 248, 0.12) 0%, transparent 60%);
            color: var(--text-main);
            font-family: 'Plus Jakarta Sans', sans-serif;
            min-height: 100vh;
            padding: 0.8rem;
            display: flex;
            flex-direction: column;
            align-items: center;
        }

        .container {
            width: 100%;
            max-width: 480px;
            display: flex;
            flex-direction: column;
            gap: 0.85rem;
        }

        .header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 0.2rem 0.2rem 0.5rem 0.2rem;
            border-bottom: 1px solid var(--border);
        }

        .brand-title {
            font-size: 1.15rem;
            font-weight: 800;
            display: flex;
            align-items: center;
            gap: 0.5rem;
            letter-spacing: -0.3px;
        }

        .status-badge {
            font-size: 0.72rem;
            color: var(--accent-emerald);
            background: rgba(16, 185, 129, 0.12);
            border: 1px solid rgba(16, 185, 129, 0.25);
            padding: 0.25rem 0.6rem;
            border-radius: 20px;
            font-family: 'JetBrains Mono', monospace;
            font-weight: 700;
            display: flex;
            align-items: center;
            gap: 0.4rem;
        }

        .status-dot {
            width: 7px;
            height: 7px;
            border-radius: 50%;
            background: var(--accent-emerald);
            box-shadow: 0 0 8px var(--accent-emerald);
        }

        /* Activity Monitor Card (Ubicado en la parte superior de la ventana de Respuestas) */
        .activity-monitor-card {
            background: rgba(13, 19, 33, 0.95);
            border: 1px solid var(--border);
            border-radius: 16px;
            padding: 0.8rem 0.9rem;
            display: flex;
            flex-direction: column;
            gap: 0.6rem;
            transition: all 0.3s cubic-bezier(0.16, 1, 0.3, 1);
            box-shadow: 0 4px 20px rgba(0, 0, 0, 0.35);
        }

        .activity-monitor-card.is-working {
            border-color: rgba(245, 158, 11, 0.6);
            box-shadow: 0 0 20px rgba(245, 158, 11, 0.25);
            background: rgba(25, 20, 10, 0.96);
        }

        .monitor-top-row {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 0.5rem;
        }

        .monitor-badge-group {
            display: flex;
            align-items: center;
            gap: 0.5rem;
            overflow: hidden;
            flex: 1;
        }

        .status-pill {
            display: inline-flex;
            align-items: center;
            gap: 0.4rem;
            padding: 0.25rem 0.6rem;
            border-radius: 20px;
            font-size: 0.72rem;
            font-family: 'JetBrains Mono', monospace;
            font-weight: 800;
            letter-spacing: 0.5px;
            flex-shrink: 0;
        }

        .status-pill.idle {
            background: rgba(16, 185, 129, 0.12);
            border: 1px solid rgba(16, 185, 129, 0.3);
            color: #34d399;
        }

        .status-pill.working {
            background: rgba(245, 158, 11, 0.2);
            border: 1px solid rgba(245, 158, 11, 0.5);
            color: #fbbf24;
            box-shadow: 0 0 10px rgba(245, 158, 11, 0.35);
        }

        .pulse-dot {
            width: 7px;
            height: 7px;
            border-radius: 50%;
            background: currentColor;
            box-shadow: 0 0 6px currentColor;
        }

        .status-pill.working .pulse-dot {
            animation: pulse-dot-anim 1s infinite;
        }

        @keyframes pulse-dot-anim {
            0%, 100% { transform: scale(1); opacity: 1; }
            50% { transform: scale(1.4); opacity: 0.5; }
        }

        .monitor-task-title {
            font-size: 0.78rem;
            font-weight: 700;
            color: var(--text-main);
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }

        .monitor-clock {
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.70rem;
            color: var(--text-muted);
            flex-shrink: 0;
        }

        .monitor-actions-box {
            display: flex;
            flex-direction: column;
            gap: 0.35rem;
            background: rgba(0, 0, 0, 0.35);
            border-radius: 10px;
            padding: 0.5rem 0.65rem;
            border: 1px solid rgba(255, 255, 255, 0.05);
        }

        .monitor-action-row {
            display: flex;
            align-items: center;
            gap: 0.45rem;
            font-size: 0.72rem;
            line-height: 1.25;
        }

        .action-time {
            font-family: 'JetBrains Mono', monospace;
            color: #7dd3fc;
            font-weight: 600;
            font-size: 0.68rem;
            flex-shrink: 0;
        }

        .action-text {
            flex: 1;
            color: #cbd5e1;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }

        .action-badge {
            font-size: 0.70rem;
            font-weight: 800;
            padding: 0.05rem 0.35rem;
            border-radius: 4px;
            flex-shrink: 0;
        }

        .action-badge.ok { color: #34d399; }
        .action-badge.work { color: #fbbf24; }
        .action-badge.err { color: #f43f5e; }

        /* Navigation Tabs */
        .nav-tabs {
            display: flex;
            gap: 0.4rem;
            background: rgba(255, 255, 255, 0.03);
            padding: 0.25rem;
            border-radius: 14px;
            border: 1px solid var(--border);
        }

        .tab-btn {
            flex: 1;
            padding: 0.68rem 0.25rem;
            background: transparent;
            border: none;
            border-radius: 10px;
            color: var(--text-muted);
            font-weight: 700;
            font-size: 0.77rem;
            cursor: pointer;
            transition: all 0.2s;
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 0.3rem;
            white-space: nowrap;
        }

        .tab-btn.active {
            background: rgba(56, 189, 248, 0.16);
            color: var(--accent-cyan);
            border: 1px solid rgba(56, 189, 248, 0.32);
            box-shadow: 0 2px 10px rgba(56, 189, 248, 0.15);
        }

        .card {
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 18px;
            padding: 1.15rem;
            backdrop-filter: blur(16px);
            box-shadow: 0 4px 20px rgba(0, 0, 0, 0.4);
            display: flex;
            flex-direction: column;
            gap: 0.8rem;
        }

        .card-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
        }

        .card-label {
            font-size: 0.95rem;
            font-weight: 700;
            display: flex;
            align-items: center;
            gap: 0.5rem;
        }

        .card-value {
            font-family: 'JetBrains Mono', monospace;
            font-size: 1.15rem;
            font-weight: 700;
            color: var(--accent-cyan);
        }

        input[type=range] {
            -webkit-appearance: none;
            width: 100%;
            height: 14px;
            border-radius: 7px;
            background: #121826;
            outline: none;
            border: 1px solid var(--border);
        }

        input[type=range]::-webkit-slider-thumb {
            -webkit-appearance: none;
            width: 28px;
            height: 28px;
            border-radius: 50%;
            background: var(--accent-cyan);
            cursor: pointer;
            box-shadow: 0 0 12px rgba(56, 189, 248, 0.6);
            border: 2px solid #fff;
        }

        .stepper-row {
            display: flex;
            justify-content: space-between;
            gap: 0.5rem;
        }

        .step-btn {
            flex: 1;
            background: rgba(255, 255, 255, 0.05);
            border: 1px solid var(--border);
            color: var(--text-main);
            padding: 0.6rem 0.3rem;
            border-radius: 10px;
            font-weight: 700;
            font-size: 0.82rem;
            cursor: pointer;
            text-align: center;
        }

        .step-btn:active {
            background: rgba(255, 255, 255, 0.15);
            transform: scale(0.97);
        }

        .music-title-bar {
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.75rem;
            color: var(--accent-purple);
            background: rgba(168, 85, 247, 0.1);
            padding: 0.55rem 0.8rem;
            border-radius: 8px;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            border: 1px solid rgba(168, 85, 247, 0.2);
        }

        .music-buttons {
            display: flex;
            gap: 0.45rem;
        }

        .btn-ctrl {
            flex: 1;
            background: rgba(168, 85, 247, 0.15);
            border: 1px solid rgba(168, 85, 247, 0.3);
            color: #d8b4fe;
            padding: 0.7rem 0.3rem;
            border-radius: 10px;
            font-weight: 700;
            font-size: 0.82rem;
            cursor: pointer;
            text-align: center;
            transition: all 0.15s;
        }
        .btn-ctrl:active { transform: scale(0.97); }

        .btn-ctrl.di-ctrl {
            background: rgba(16, 185, 129, 0.15);
            border: 1px solid rgba(16, 185, 129, 0.35);
            color: #6ee7b7;
        }
        .btn-ctrl.di-ctrl:active {
            background: rgba(16, 185, 129, 0.28);
        }

        .btn-ctrl.di-stop {
            background: rgba(244, 63, 94, 0.15);
            border: 1px solid rgba(244, 63, 94, 0.35);
            color: #fda4af;
        }
        .btn-ctrl.di-stop:active {
            background: rgba(244, 63, 94, 0.28);
        }

        .preset-grid {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 0.8rem;
        }

        .preset-btn {
            background: rgba(255, 255, 255, 0.04);
            border: 1px solid var(--border);
            border-radius: 14px;
            padding: 0.9rem;
            display: flex;
            flex-direction: column;
            gap: 0.3rem;
            cursor: pointer;
            text-align: left;
        }

        .preset-btn.active {
            border-color: var(--accent-cyan);
            background: rgba(56, 189, 248, 0.12);
        }

        /* Nav Historial */
        .history-nav-bar {
            display: flex;
            justify-content: space-between;
            align-items: center;
            background: rgba(255, 255, 255, 0.03);
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 0.4rem 0.6rem;
        }

        .nav-history-btn {
            background: rgba(255, 255, 255, 0.07);
            border: 1px solid var(--border);
            color: var(--text-main);
            padding: 0.4rem 0.7rem;
            border-radius: 8px;
            font-size: 0.8rem;
            font-weight: 700;
            cursor: pointer;
        }

        .nav-history-btn:disabled {
            opacity: 0.3;
            cursor: not-allowed;
        }

        .chat-response-box {
            background: var(--bg-inner);
            border: 1px solid var(--border);
            border-radius: 14px;
            padding: 1.1rem;
            max-height: 440px;
            overflow-y: auto;
            font-size: 0.88rem;
            line-height: 1.65;
            color: #e2e8f0;
            white-space: pre-wrap;
            word-break: break-word;
        }

        .chat-response-box h1, .chat-response-box h2, .chat-response-box h3 {
            color: var(--accent-cyan);
            margin-top: 0.8rem;
            margin-bottom: 0.4rem;
            font-size: 1.05rem;
        }

        .audio-player-card {
            background: rgba(16, 185, 129, 0.08);
            border: 1px solid rgba(16, 185, 129, 0.25);
            border-radius: 12px;
            padding: 0.85rem;
            display: flex;
            flex-direction: column;
            gap: 0.6rem;
        }

        .speed-btn {
            background: rgba(16, 185, 129, 0.2);
            border: 1px solid rgba(16, 185, 129, 0.4);
            color: #6ee7b7;
            padding: 0.3rem 0.5rem;
            border-radius: 8px;
            font-size: 0.75rem;
            font-weight: 700;
            cursor: pointer;
        }

        audio { width: 100%; height: 38px; }

        /* Botones de Destino Inmediato de Audio */
        .btn-play-loc {
            flex: 1;
            background: rgba(56, 189, 248, 0.12);
            border: 1px solid rgba(56, 189, 248, 0.3);
            color: #7dd3fc;
            padding: 0.5rem 0.3rem;
            border-radius: 8px;
            font-size: 0.78rem;
            font-weight: 700;
            cursor: pointer;
            text-align: center;
        }
        .btn-play-loc:active { background: rgba(56, 189, 248, 0.25); }

        /* Botones de Motores de Síntesis */
        .btn-synth-engine {
            flex: 1;
            background: rgba(245, 158, 11, 0.12);
            border: 1px solid rgba(245, 158, 11, 0.3);
            color: #fcd34d;
            padding: 0.5rem 0.3rem;
            border-radius: 8px;
            font-size: 0.78rem;
            font-weight: 700;
            cursor: pointer;
            text-align: center;
        }
        .btn-synth-engine:active { background: rgba(245, 158, 11, 0.25); }

        .option-box {
            display: flex;
            flex-direction: column;
            gap: 0.5rem;
            background: rgba(255, 255, 255, 0.025);
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 0.75rem;
        }

        .option-row {
            display: flex;
            align-items: center;
            gap: 0.6rem;
            font-size: 0.82rem;
            cursor: pointer;
        }

        .option-row input[type=radio] {
            accent-color: var(--accent-cyan);
            width: 17px;
            height: 17px;
        }

        .attachment-bar {
            display: flex;
            gap: 0.5rem;
            align-items: center;
        }

        .btn-attach {
            background: rgba(255, 255, 255, 0.05);
            border: 1px solid var(--border);
            color: var(--text-main);
            padding: 0.5rem 0.8rem;
            border-radius: 10px;
            font-size: 0.82rem;
            font-weight: 700;
            cursor: pointer;
            display: flex;
            align-items: center;
            gap: 0.4rem;
        }

        .btn-attach.active-record {
            background: rgba(244, 63, 94, 0.2);
            border-color: var(--accent-rose);
            color: #fda4af;
            animation: pulse-red 1.2s infinite;
        }

        @keyframes pulse-red {
            0%, 100% { opacity: 1; }
            50% { opacity: 0.6; }
        }

        .preview-box {
            display: none;
            background: rgba(56, 189, 248, 0.08);
            border: 1px solid rgba(56, 189, 248, 0.3);
            border-radius: 10px;
            padding: 0.5rem 0.8rem;
            font-size: 0.78rem;
            align-items: center;
            justify-content: space-between;
        }

        .chat-input-area {
            width: 100%;
            background: var(--bg-inner);
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 0.85rem;
            color: var(--text-main);
            font-family: inherit;
            font-size: 0.9rem;
            resize: none;
            min-height: 90px;
        }

        .chat-input-area:focus {
            outline: none;
            border-color: var(--accent-cyan);
        }

        .btn-send {
            width: 100%;
            background: linear-gradient(135deg, var(--accent-cyan), #0284c7);
            color: #040812;
            font-weight: 800;
            border: none;
            border-radius: 12px;
            padding: 0.9rem;
            font-size: 0.95rem;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 0.5rem;
            transition: all 0.2s;
        }

        .btn-send:active { transform: scale(0.98); }

        /* Historial de Peticiones Recientes */
        .recent-prompt-item {
            background: rgba(255, 255, 255, 0.03);
            border: 1px solid var(--border);
            border-radius: 9px;
            padding: 0.5rem 0.65rem;
            display: flex;
            flex-direction: column;
            gap: 0.2rem;
            cursor: pointer;
            transition: all 0.2s;
        }

        .recent-prompt-item:hover, .recent-prompt-item:active {
            background: rgba(56, 189, 248, 0.08);
            border-color: var(--accent-cyan);
            transform: translateY(-1px);
        }

        .prompt-item-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            font-size: 0.68rem;
        }

        .prompt-item-source {
            font-weight: 700;
        }

        .prompt-item-time {
            font-family: 'JetBrains Mono', monospace;
            color: var(--text-muted);
        }

        .prompt-item-text {
            font-size: 0.77rem;
            color: #e2e8f0;
            line-height: 1.35;
            display: -webkit-box;
            -webkit-line-clamp: 2;
            -webkit-box-orient: vertical;
            overflow: hidden;
            text-overflow: ellipsis;
        }

        .toast {
            position: fixed;
            bottom: 20px;
            left: 50%;
            transform: translateX(-50%) translateY(100px);
            background: #0f172a;
            border: 1px solid var(--accent-cyan);
            color: #fff;
            padding: 0.8rem 1.4rem;
            border-radius: 30px;
            font-size: 0.85rem;
            font-weight: 700;
            box-shadow: 0 10px 25px rgba(0, 0, 0, 0.6);
            opacity: 0;
            transition: all 0.3s cubic-bezier(0.16, 1, 0.3, 1);
            z-index: 1000;
            display: flex;
            align-items: center;
            gap: 0.5rem;
        }

        .toast.show {
            transform: translateX(-50%) translateY(0);
            opacity: 1;
        }
    </style>
</head>
<body>
    <div class="container">
        <!-- Header -->
        <div class="header">
            <div class="brand-title">
                <span>⚡</span>
                <span>Antigravity Hub Pro</span>
            </div>
            <div class="status-badge">
                <span class="status-dot"></span>
                <span>Tailscale A21s</span>
            </div>
        </div>

        <!-- Pestañas Principales Separadas -->
        <div class="nav-tabs">
            <button class="tab-btn" id="tabBtnSend" onclick="switchTab('send')">
                <span>✍️</span><span>Enviar Prompt</span>
            </button>
            <button class="tab-btn" id="tabBtnResponses" onclick="switchTab('responses')">
                <span>📖</span><span>Respuestas & Voz</span>
            </button>
            <button class="tab-btn" id="tabBtnAudio" onclick="switchTab('audio')">
                <span>🎧</span><span>Audio & Música</span>
            </button>
        </div>

        <!-- ========================================== -->
        <!-- PESTAÑA 1: ENVIAR PROMPT & MULTIMEDIA      -->
        <!-- ========================================== -->
        <div class="container" id="tabSend" style="display:none;">
            <!-- Historial de las 2 Últimas Peticiones (Celular & Computador) -->
            <div class="card" style="padding: 0.9rem; gap: 0.65rem;">
                <div style="display:flex; justify-content:space-between; align-items:center;">
                    <span class="card-label" style="font-size:0.86rem;">🕒 Últimas Peticiones Enviadas</span>
                    <span style="font-size:0.70rem; color:var(--text-muted);">Toca una para reutilizar</span>
                </div>

                <!-- Peticiones Celular (2) -->
                <div style="display:flex; flex-direction:column; gap:0.35rem;">
                    <span style="font-size:0.70rem; font-weight:700; color:var(--accent-cyan); text-transform:uppercase; display:flex; align-items:center; gap:0.3rem;">
                        <span>📱 Celular (Últimas 2)</span>
                    </span>
                    <div id="recentMobilePrompts" style="display:flex; flex-direction:column; gap:0.3rem;">
                        <div style="font-size:0.72rem; color:var(--text-muted); padding:0.3rem;">Cargando peticiones...</div>
                    </div>
                </div>

                <!-- Peticiones Computador (2) -->
                <div style="display:flex; flex-direction:column; gap:0.35rem; margin-top:0.3rem; border-top:1px solid rgba(255,255,255,0.05); padding-top:0.4rem;">
                    <span style="font-size:0.70rem; font-weight:700; color:var(--accent-purple); text-transform:uppercase; display:flex; align-items:center; gap:0.3rem;">
                        <span>💻 Computador (Últimas 2)</span>
                    </span>
                    <div id="recentLaptopPrompts" style="display:flex; flex-direction:column; gap:0.3rem;">
                        <div style="font-size:0.72rem; color:var(--text-muted); padding:0.3rem;">Cargando peticiones...</div>
                    </div>
                </div>
            </div>

            <div class="card">
                <span class="card-label">✍️ Redactar Petición / Multimedia</span>
                
                <!-- Destino de Audio para la FUTURA RESPUESTA -->
                <div class="option-box">
                    <span style="font-size:0.74rem; font-weight:700; color:var(--accent-cyan);">🔊 PROGRAMAR RESPUESTA: ¿DÓNDE DEBE SONAR AL CONTESTARTE?</span>
                    <div style="display:flex; gap:0.8rem; margin-top:0.2rem;">
                        <label class="option-row">
                            <input type="radio" name="audioTarget" value="both" checked onchange="saveAudioTarget(this.value)">
                            <span>🎧 Ambos</span>
                        </label>
                        <label class="option-row">
                            <input type="radio" name="audioTarget" value="mobile" onchange="saveAudioTarget(this.value)">
                            <span>📱 Celular</span>
                        </label>
                        <label class="option-row">
                            <input type="radio" name="audioTarget" value="laptop" onchange="saveAudioTarget(this.value)">
                            <span>💻 Laptop</span>
                        </label>
                    </div>
                </div>

                <!-- Modo de Inyección -->
                <div class="option-box">
                    <span style="font-size:0.74rem; font-weight:700; color:var(--text-muted);">⚙️ MODO DE PROCESAMIENTO</span>
                    <label class="option-row">
                        <input type="radio" name="sendMode" value="screen" checked>
                        <span>🖥️ <b>En Pantalla Laptop:</b> Escribe en Antigravity y presiona Enter</span>
                    </label>
                    <label class="option-row">
                        <input type="radio" name="sendMode" value="agy_bg">
                        <span>⚡ <b>AGY Silencioso:</b> Ejecuta en 2do plano sin mover la pantalla</span>
                    </label>
                    <label class="option-row">
                        <input type="radio" name="sendMode" value="log">
                        <span>📝 <b>Solo Mensaje / Cola:</b> Guarda y notifica en laptop</span>
                    </label>
                </div>

                <!-- Barra de Adjuntos (Voz, Imagen, Documento) -->
                <div class="attachment-bar">
                    <button class="btn-attach" id="btnRecordVoice" onclick="toggleVoiceRecording()">
                        <span id="recordIcon">🎙️</span>
                        <span id="recordLabel">Grabar Audio</span>
                    </button>
                    <button class="btn-attach" onclick="document.getElementById('fileInput').click()">
                        <span>📎 Adjuntar Archivo</span>
                    </button>
                    <input type="file" id="fileInput" style="display:none;" onchange="onFileSelected(event)">
                </div>

                <!-- Preview del Adjunto -->
                <div class="preview-box" id="attachmentPreview">
                    <span id="previewText">📎 Archivo adjunto</span>
                    <button onclick="clearAttachment()" style="background:none; border:none; color:var(--accent-rose); font-weight:bold; cursor:pointer;">✖ Quitar</button>
                </div>

                <textarea class="chat-input-area" id="txtMessage" placeholder="Escribe tu mensaje, instrucción o comando aquí..."></textarea>
                <button class="btn-send" id="btnSend" onclick="sendMessage()">
                    <span>🚀 Enviar a Antigravity</span>
                </button>
            </div>
        </div>

        <!-- ========================================== -->
        <!-- PESTAÑA 2: RESPUESTAS & LOCUCIÓN HABLADA    -->
        <!-- ========================================== -->
        <div class="container" id="tabResponses" style="display:none;">
            <!-- MONITOR EN VIVO: WORKING Y ÚLTIMAS 3 ACCIONES (EN LA PARTE SUPERIOR DE RESPUESTAS) -->
            <div class="activity-monitor-card" id="activityMonitor">
                <div class="monitor-top-row">
                    <div class="monitor-badge-group">
                        <span class="status-pill idle" id="monitorStatusPill">
                            <span class="pulse-dot"></span>
                            <span id="monitorStatusText">IDLE</span>
                        </span>
                        <span class="monitor-task-title" id="monitorTaskTitle">Esperando instrucciones</span>
                    </div>
                    <span class="monitor-clock" id="monitorClock">--:--:--</span>
                </div>
                <div class="monitor-actions-box" id="monitorActionsBox">
                    <div class="monitor-action-row">
                        <span class="action-time">--:--</span>
                        <span class="action-text">Conectando con Antigravity...</span>
                        <span class="action-badge ok">✓</span>
                    </div>
                </div>
            </div>

            <div class="card">
                <div class="card-header">
                    <span class="card-label">📖 Historial de Respuestas</span>
                    <span style="font-size:0.75rem; color:var(--accent-cyan); font-family:'JetBrains Mono';" id="lblLiveStatus">● Live</span>
                </div>

                <!-- Barra de Navegación del Historial -->
                <div class="history-nav-bar">
                    <button class="nav-history-btn" id="btnPrevResp" onclick="navigateHistory(-1)">◀️ Anterior</button>
                    <span style="font-size:0.78rem; font-weight:700; color:var(--text-muted);" id="lblHistoryIndex">1 / 1</span>
                    <button class="nav-history-btn" id="btnNextResp" onclick="navigateHistory(1)">Siguiente ▶️</button>
                </div>

                <div class="chat-response-box" id="responseBox">
                    Cargando respuestas...
                </div>

                <!-- Reproductor de Audio y Opciones Inmediatas -->
                <div class="audio-player-card">
                    <div style="display:flex; justify-content:space-between; align-items:center;">
                        <span style="font-size:0.75rem; font-weight:700; color:var(--accent-emerald);">🔊 Audio de Locución:</span>
                        <div style="display:flex; gap:0.4rem;">
                            <button class="speed-btn" onclick="changeSpeed(1.0)">1.0x</button>
                            <button class="speed-btn" onclick="changeSpeed(1.25)">1.25x</button>
                            <button class="speed-btn" onclick="changeSpeed(1.5)">1.5x</button>
                        </div>
                    </div>
                    <audio id="audioPlayer" controls src=""></audio>

                    <!-- CONTROLES ESTILO MÚSICA PARA EL AUDIO DE RESPUESTAS DE IA (ANTERIOR, PAUSAR, DETENER, SIGUIENTE) -->
                    <div style="margin-top:0.3rem;">
                        <span style="font-size:0.70rem; font-weight:700; color:var(--text-muted); text-transform:uppercase;">Control de Locución IA (Móvil & Laptop):</span>
                        <div class="music-buttons" style="margin-top:0.35rem;">
                            <button class="btn-ctrl di-ctrl" onclick="aiAudioCmd('prev')">⏮️ Anterior</button>
                            <button class="btn-ctrl di-ctrl" id="btnDiRespPP" onclick="aiAudioCmd('toggle')">⏯️ Pausar</button>
                            <button class="btn-ctrl di-stop" onclick="aiAudioCmd('stop')">⏹️ Detener</button>
                            <button class="btn-ctrl di-ctrl" onclick="aiAudioCmd('next')">⏭️ Siguiente</button>
                        </div>
                    </div>

                    <!-- Opciones de DÓNDE SONARÁ ESTE MENSAJE AHORA -->
                    <div style="margin-top:0.4rem; border-top:1px solid rgba(255,255,255,0.06); padding-top:0.4rem;">
                        <span style="font-size:0.70rem; font-weight:700; color:var(--text-muted); text-transform:uppercase;">¿Dónde reproducir este audio ahora?</span>
                        <div style="display:flex; gap:0.5rem; margin-top:0.3rem;">
                            <button class="btn-play-loc" onclick="playCurrentAudio('mobile')">📱 En Celular</button>
                            <button class="btn-play-loc" onclick="playCurrentAudio('laptop')">💻 En Laptop</button>
                            <button class="btn-play-loc" onclick="playCurrentAudio('both')">🎧 En Ambos</button>
                        </div>
                    </div>

                    <!-- Botones para CONVERTIR con Edge TTS o Piper -->
                    <div style="margin-top:0.5rem; border-top:1px solid rgba(255,255,255,0.06); padding-top:0.4rem;">
                        <span style="font-size:0.70rem; font-weight:700; color:var(--text-muted); text-transform:uppercase;">Sintetizar este mensaje con:</span>
                        <div style="display:flex; gap:0.5rem; margin-top:0.3rem;">
                            <button class="btn-synth-engine" onclick="convertCurrentAudio('edge')">🌐 Edge TTS (Nube)</button>
                            <button class="btn-synth-engine" onclick="convertCurrentAudio('piper')">⚡ Piper (Local 0.2s)</button>
                        </div>
                    </div>
                </div>
            </div>
        </div>

        <!-- ========================================== -->
        <!-- PESTAÑA 3: AUDIO & MÚSICA                 -->
        <!-- ========================================== -->
        <div class="container" id="tabAudio" style="display:none;">
            <div class="card">
                <div style="font-size: 0.78rem; color: var(--text-muted); font-weight: 700; text-transform: uppercase;">
                    Perfiles de Sonido
                </div>
                <div class="preset-grid">
                    <button class="preset-btn" id="btnPresetCalle" onclick="applyPreset('calle')">
                        <span style="font-weight:700; font-size:0.92rem;">⚡ Modo Calle</span>
                        <span style="font-size:0.72rem; color:var(--text-muted);">Master 170% (+Boost)<br>Música: 18% | Di: 100%</span>
                    </button>
                    <button class="preset-btn" id="btnPresetNormal" onclick="applyPreset('normal')">
                        <span style="font-weight:700; font-size:0.92rem;">🏠 Modo Normal</span>
                        <span style="font-size:0.72rem; color:var(--text-muted);">Master 100% (Base)<br>Música: 28% | Di: 60%</span>
                    </button>
                </div>
            </div>

            <!-- Master -->
            <div class="card">
                <div class="card-header">
                    <span class="card-label">🔊 Altavoz General (Master)</span>
                    <span class="card-value" id="valMaster">--%</span>
                </div>
                <input type="range" id="slideMaster" min="0" max="170" value="100" oninput="onMasterInput(this.value)">
                <div class="stepper-row">
                    <button class="step-btn" onclick="stepMaster(-5)">-5%</button>
                    <button class="step-btn" onclick="setMaster(100)">100%</button>
                    <button class="step-btn" onclick="setMaster(170)">170%</button>
                    <button class="step-btn" onclick="stepMaster(5)">+5%</button>
                </div>
            </div>

            <!-- Música mpv -->
            <div class="card">
                <div class="card-header">
                    <span class="card-label">🎵 Música de Fondo (mpv)</span>
                    <span class="card-value" style="color:var(--accent-purple);" id="valMusic">--%</span>
                </div>
                <div class="music-title-bar" id="musicTitle">🎵 Cargando música...</div>
                <input type="range" id="slideMusic" min="0" max="100" value="18" style="background:#1a1329;" oninput="onMusicInput(this.value)">
                <div class="stepper-row">
                    <button class="step-btn" onclick="stepMusic(-3)">-3%</button>
                    <button class="step-btn" onclick="setMusic(18)">18%</button>
                    <button class="step-btn" onclick="setMusic(28)">28%</button>
                    <button class="step-btn" onclick="stepMusic(3)">+3%</button>
                </div>
                <div class="music-buttons">
                    <button class="btn-ctrl" onclick="musicCmd('prev')">⏮️ Anterior</button>
                    <button class="btn-ctrl" id="btnPlayPause" onclick="musicCmd('toggle')">⏯️ Pausar</button>
                    <button class="btn-ctrl" onclick="musicCmd('next')">⏭️ Siguiente</button>
                </div>
            </div>

            <!-- Respuestas VLC con CONTROLES ESTILO MÚSICA (ANTERIOR, PAUSAR/REANUDAR, DETENER, SIGUIENTE) -->
            <div class="card">
                <div class="card-header">
                    <span class="card-label">🗣️ Respuestas de IA (VLC Di)</span>
                    <span class="card-value" style="color:var(--accent-emerald);" id="valDi">--%</span>
                </div>
                <input type="range" id="slideDi" min="0" max="100" value="100" style="background:#0e241b;" oninput="onDiInput(this.value)">
                <div class="stepper-row">
                    <button class="step-btn" onclick="stepDi(-5)">-5%</button>
                    <button class="step-btn" onclick="setDi(100)">100%</button>
                    <button class="step-btn" onclick="setDi(60)">60%</button>
                    <button class="step-btn" onclick="stepDi(5)">+5%</button>
                </div>

                <div style="font-size:0.72rem; font-weight:700; color:var(--text-muted); text-transform:uppercase; margin-top:0.4rem;">
                    Controles de Reproducción de Voz (VLC & Móvil)
                </div>
                <div class="music-buttons">
                    <button class="btn-ctrl di-ctrl" onclick="aiAudioCmd('prev')">⏮️ Anterior</button>
                    <button class="btn-ctrl di-ctrl" id="btnDiAudioPP" onclick="aiAudioCmd('toggle')">⏯️ Pausar</button>
                    <button class="btn-ctrl di-stop" onclick="aiAudioCmd('stop')">⏹️ Detener</button>
                    <button class="btn-ctrl di-ctrl" onclick="aiAudioCmd('next')">⏭️ Siguiente</button>
                </div>
            </div>
        </div>
    </div>

    <!-- Toast Notification -->
    <div class="toast" id="toast">
        <span id="toastIcon">✅</span>
        <span id="toastMsg">Mensaje procesado</span>
    </div>

    <script>
        let isSliding = false;
        let slideTimer = null;
        let responsesHistory = [];
        let currentHistoryIndex = 0;
        let lastKnownHistoryLen = 0;
        let selectedAttachment = null;
        let mediaRecorder = null;
        let audioChunks = [];
        let isRecording = false;

        function showToast(msg, icon = '✅') {
            const t = document.getElementById('toast');
            document.getElementById('toastMsg').innerText = msg;
            document.getElementById('toastIcon').innerText = icon;
            t.classList.add('show');
            setTimeout(() => t.classList.remove('show'), 3500);
        }

        // ==========================================
        // GESTIÓN DE PESTAÑAS Y PERSISTENCIA TRAS RECARGA
        // ==========================================
        function switchTab(tab, save = true) {
            if (save) {
                try {
                    localStorage.setItem('active_mobile_tab', tab);
                } catch(e) {}
            }
            const tabs = ['send', 'responses', 'audio'];
            tabs.forEach(t => {
                const cap = t.charAt(0).toUpperCase() + t.slice(1);
                const tabEl = document.getElementById('tab' + cap);
                const btnEl = document.getElementById('tabBtn' + cap);
                if (t === tab) {
                    if (tabEl) tabEl.style.display = 'flex';
                    if (btnEl) btnEl.classList.add('active');
                } else {
                    if (tabEl) tabEl.style.display = 'none';
                    if (btnEl) btnEl.classList.remove('active');
                }
            });

            if (tab === 'responses') {
                loadHistoryData(false);
                pollAgentStatus();
            } else if (tab === 'send') {
                loadRecentPrompts();
            }
        }

        // ==========================================
        // MONITOR EN VIVO: WORKING & ÚLTIMAS 3 ACCIONES
        // ==========================================
        function escapeHtml(str) {
            return String(str).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
        }

        function pollAgentStatus() {
            fetch('/api/agent_status')
                .then(r => r.json())
                .then(d => {
                    const monitor = document.getElementById('activityMonitor');
                    const pill = document.getElementById('monitorStatusPill');
                    const statusText = document.getElementById('monitorStatusText');
                    const taskTitle = document.getElementById('monitorTaskTitle');
                    const clock = document.getElementById('monitorClock');
                    const actionsBox = document.getElementById('monitorActionsBox');

                    if (!monitor || !pill) return;

                    const isWorking = (d.state === 'WORKING');
                    if (isWorking) {
                        monitor.classList.add('is-working');
                        pill.className = 'status-pill working';
                        statusText.innerText = 'WORKING';
                    } else {
                        monitor.classList.remove('is-working');
                        pill.className = 'status-pill idle';
                        statusText.innerText = 'IDLE';
                    }

                    taskTitle.innerText = d.current_task || (isWorking ? 'Trabajando...' : 'Esperando instrucciones');
                    clock.innerText = d.updated_at || '';

                    if (d.recent_actions && d.recent_actions.length > 0) {
                        actionsBox.innerHTML = d.recent_actions.slice(0, 3).map(a => {
                            const isErr = a.status === 'ERROR';
                            const isWork = a.status === 'WORKING';
                            const badgeClass = isErr ? 'err' : (isWork ? 'work' : 'ok');
                            const icon = isErr ? '✖' : (isWork ? '⚡' : '✓');
                            return `
                                <div class="monitor-action-row">
                                    <span class="action-time">${a.time || ''}</span>
                                    <span class="action-text">${escapeHtml(a.action || '')}</span>
                                    <span class="action-badge ${badgeClass}">${icon}</span>
                                </div>
                            `;
                        }).join('');
                    } else {
                        actionsBox.innerHTML = '<div class="monitor-action-row"><span class="action-text" style="color:var(--text-muted);">Sin acciones registradas aún</span></div>';
                    }
                })
                .catch(err => console.error("Error polling agent status:", err));
        }

        // ==========================================
        // HISTORIAL DE LAS 2 ÚLTIMAS PETICIONES
        // ==========================================
        function loadRecentPrompts() {
            fetch('/api/recent_prompts')
                .then(r => r.json())
                .then(d => {
                    const mobBox = document.getElementById('recentMobilePrompts');
                    const lapBox = document.getElementById('recentLaptopPrompts');
                    if (!mobBox || !lapBox) return;

                    if (d.mobile && d.mobile.length > 0) {
                        mobBox.innerHTML = d.mobile.map(p => `
                            <div class="recent-prompt-item" onclick="fillPromptInput(${JSON.stringify(p.text)})">
                                <div class="prompt-item-header">
                                    <span class="prompt-item-source" style="color:var(--accent-cyan);">📱 Celular</span>
                                    <span class="prompt-item-time">${escapeHtml(p.time || '')}</span>
                                </div>
                                <div class="prompt-item-text">${escapeHtml(p.text)}</div>
                            </div>
                        `).join('');
                    } else {
                        mobBox.innerHTML = '<div style="font-size:0.72rem; color:var(--text-muted); padding:0.2rem;">Sin peticiones móviles registradas</div>';
                    }

                    if (d.laptop && d.laptop.length > 0) {
                        lapBox.innerHTML = d.laptop.map(p => `
                            <div class="recent-prompt-item" onclick="fillPromptInput(${JSON.stringify(p.text)})">
                                <div class="prompt-item-header">
                                    <span class="prompt-item-source" style="color:var(--accent-purple);">💻 Computador</span>
                                    <span class="prompt-item-time">${escapeHtml(p.time || '')}</span>
                                </div>
                                <div class="prompt-item-text">${escapeHtml(p.text)}</div>
                            </div>
                        `).join('');
                    } else {
                        lapBox.innerHTML = '<div style="font-size:0.72rem; color:var(--text-muted); padding:0.2rem;">Sin peticiones de laptop registradas</div>';
                    }
                })
                .catch(e => console.error("Error cargando peticiones:", e));
        }

        function fillPromptInput(txt) {
            const area = document.getElementById('txtMessage');
            if (area) {
                area.value = txt;
                area.focus();
                area.scrollIntoView({ behavior: 'smooth', block: 'center' });
                showToast("Petición copiada al editor", "📋");
            }
        }

        // ==========================================
        // CONTROLES DE AUDIO DE RESPUESTAS DE IA (ESTILO MÚSICA)
        // ==========================================
        function aiAudioCmd(cmd) {
            const ap = document.getElementById('audioPlayer');
            if (cmd === 'prev') {
                navigateHistory(-1);
                playCurrentAudio('mobile');
                showToast("Respuesta anterior", "⏮️");
            } else if (cmd === 'next') {
                navigateHistory(1);
                playCurrentAudio('mobile');
                showToast("Siguiente respuesta", "⏭️");
            } else if (cmd === 'stop') {
                if (ap) {
                    ap.pause();
                    ap.currentTime = 0;
                }
                fetch('/api/ai_audio_ctrl?cmd=stop', { method: 'POST' })
                    .then(r => r.json())
                    .then(d => {
                        showToast("Audio de IA detenido", "⏹️");
                        updateDiButtons(true);
                    });
            } else if (cmd === 'toggle') {
                let mobilePaused = true;
                if (ap && ap.src) {
                    if (ap.paused) {
                        ap.play().then(() => {
                            mobilePaused = false;
                            updateDiButtons(false);
                            showToast("Reanudando audio", "▶️");
                        }).catch(e => console.log(e));
                    } else {
                        ap.pause();
                        mobilePaused = true;
                        updateDiButtons(true);
                        showToast("Audio pausado", "⏸️");
                    }
                }
                fetch('/api/ai_audio_ctrl?cmd=toggle', { method: 'POST' })
                    .then(r => r.json())
                    .then(d => {
                        if (d.msg) showToast(d.msg, "🗣️");
                    });
            }
        }

        function updateDiButtons(isPaused) {
            const b1 = document.getElementById('btnDiAudioPP');
            const b2 = document.getElementById('btnDiRespPP');
            const label = isPaused ? '▶️ Reanudar' : '⏸️ Pausar';
            if (b1) b1.innerText = label;
            if (b2) b2.innerText = label;
        }

        // ==========================================
        // AUDIO STATUS & SLIDERS
        // ==========================================
        function refreshStatus() {
            if (isSliding) return;
            fetch('/api/status')
                .then(r => r.json())
                .then(d => {
                    document.getElementById('valMaster').innerText = d.master_volume + '%';
                    document.getElementById('slideMaster').value = d.master_volume;

                    document.getElementById('valMusic').innerText = d.music_volume + '%';
                    document.getElementById('slideMusic').value = d.music_volume;
                    document.getElementById('musicTitle').innerText = '🎵 ' + d.music_title;

                    document.getElementById('valDi').innerText = d.di_volume + '%';
                    document.getElementById('slideDi').value = d.di_volume;

                    const btnPP = document.getElementById('btnPlayPause');
                    btnPP.innerText = d.music_paused ? '▶️ Reanudar' : '⏸️ Pausar';

                    if (d.preset === 'calle') {
                        document.getElementById('btnPresetCalle').classList.add('active');
                        document.getElementById('btnPresetNormal').classList.remove('active');
                    } else {
                        document.getElementById('btnPresetNormal').classList.add('active');
                        document.getElementById('btnPresetCalle').classList.remove('active');
                    }
                }).catch(e => console.error(e));
        }

        function markSliding() {
            isSliding = true;
            clearTimeout(slideTimer);
            slideTimer = setTimeout(() => { isSliding = false; }, 1500);
        }

        function onMasterInput(val) {
            markSliding();
            document.getElementById('valMaster').innerText = val + '%';
            fetch('/api/set_master', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({ volume: parseInt(val) })
            });
        }
        function setMaster(v) { document.getElementById('slideMaster').value = v; onMasterInput(v); }
        function stepMaster(s) { setMaster(Math.max(0, Math.min(170, parseInt(document.getElementById('slideMaster').value) + s))); }

        function onMusicInput(val) {
            markSliding();
            document.getElementById('valMusic').innerText = val + '%';
            fetch('/api/set_music', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({ volume: parseInt(val) })
            });
        }
        function setMusic(v) { document.getElementById('slideMusic').value = v; onMusicInput(v); }
        function stepMusic(s) { setMusic(Math.max(0, Math.min(100, parseInt(document.getElementById('slideMusic').value) + s))); }

        function onDiInput(val) {
            markSliding();
            document.getElementById('valDi').innerText = val + '%';
            fetch('/api/set_di', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({ volume: parseInt(val) })
            });
        }
        function setDi(v) { document.getElementById('slideDi').value = v; onDiInput(v); }
        function stepDi(s) { setDi(Math.max(0, Math.min(100, parseInt(document.getElementById('slideDi').value) + s))); }

        function musicCmd(cmd) {
            fetch('/api/music_ctrl?cmd=' + cmd, { method: 'POST' }).then(() => refreshStatus());
        }

        function applyPreset(preset) {
            markSliding();
            fetch('/api/set_preset', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({ preset })
            }).then(() => setTimeout(refreshStatus, 300));
        }

        function saveAudioTarget(val) {
            fetch('/api/set_mobile_config', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({ audio_target: val })
            });
        }

        // ==========================================
        // HISTORIAL NAVEGABLE & LIVE POLLING
        // ==========================================
        function loadHistoryData(isLiveUpdate = false) {
            fetch('/api/responses_history')
                .then(r => r.json())
                .then(data => {
                    responsesHistory = data;
                    if (responsesHistory.length === 0) return;

                    if (responsesHistory.length > lastKnownHistoryLen) {
                        const wasAtEnd = (currentHistoryIndex === lastKnownHistoryLen - 1) || (lastKnownHistoryLen === 0);
                        lastKnownHistoryLen = responsesHistory.length;
                        if (wasAtEnd || !isLiveUpdate) {
                            currentHistoryIndex = responsesHistory.length - 1;
                        }
                        renderCurrentResponse();

                        if (isLiveUpdate) {
                            showToast("¡Nueva respuesta recibida!", "⚡");
                            const audioT = document.querySelector('input[name="audioTarget"]:checked')?.value || 'both';
                            if (audioT === 'mobile' || audioT === 'both') {
                                setTimeout(() => {
                                    const ap = document.getElementById('audioPlayer');
                                    ap.play().catch(e => console.log("Auto-play esperando toque:", e));
                                }, 600);
                            }
                        }
                    } else {
                        renderCurrentResponse();
                    }
                });
        }

        function renderCurrentResponse() {
            if (responsesHistory.length === 0) return;
            const item = responsesHistory[currentHistoryIndex];
            document.getElementById('lblHistoryIndex').innerText = (currentHistoryIndex + 1) + ' / ' + responsesHistory.length;
            document.getElementById('btnPrevResp').disabled = (currentHistoryIndex <= 0);
            document.getElementById('btnNextResp').disabled = (currentHistoryIndex >= responsesHistory.length - 1);

            document.getElementById('responseBox').innerText = item.markdown || item.text || "Sin contenido";

            const ap = document.getElementById('audioPlayer');
            ap.src = '/api/get_history_audio?id=' + item.id + '&t=' + Date.now();
        }

        function navigateHistory(direction) {
            const newIdx = currentHistoryIndex + direction;
            if (newIdx >= 0 && newIdx < responsesHistory.length) {
                currentHistoryIndex = newIdx;
                renderCurrentResponse();
            }
        }

        // ==========================================
        // REPRODUCCIÓN INMEDIATA & CONVERSIÓN DUAL
        // ==========================================
        function playCurrentAudio(target) {
            const item = responsesHistory[currentHistoryIndex];
            if (!item) return;

            if (target === 'mobile' || target === 'both') {
                const ap = document.getElementById('audioPlayer');
                ap.play().then(() => {
                    showToast("Sonando en Celular", "📱");
                    updateDiButtons(false);
                }).catch(e => {
                    showToast("Toca play en el reproductor", "⚠️");
                });
            }

            if (target === 'laptop' || target === 'both') {
                fetch('/api/play_audio_on_laptop', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({ id: item.id })
                })
                .then(r => r.json())
                .then(d => {
                    if (d.status === 'ok') {
                        showToast("Sonando en Laptop (VLC 100%)", "💻");
                        updateDiButtons(false);
                    } else {
                        showToast(d.msg || "Error", "❌");
                    }
                });
            }
        }

        function convertCurrentAudio(engine) {
            const item = responsesHistory[currentHistoryIndex];
            if (!item) return;

            const name = engine === 'piper' ? 'Piper Local' : 'Edge TTS Nube';
            showToast('Sintetizando con ' + name + '...', '⏳');

            fetch('/api/convert_audio', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({ id: item.id, engine: engine })
            })
            .then(r => r.json())
            .then(d => {
                if (d.status === 'ok') {
                    showToast("Sintetizado con " + name, "✅");
                    item.has_audio = true;
                    renderCurrentResponse();
                    setTimeout(() => {
                        document.getElementById('audioPlayer').play();
                        updateDiButtons(false);
                    }, 400);
                } else {
                    showToast(d.msg || "Error al sintetizar", "❌");
                }
            })
            .catch(e => {
                showToast("Error de conexión al sintetizar", "❌");
            });
        }

        function changeSpeed(spd) {
            const player = document.getElementById('audioPlayer');
            player.playbackRate = spd;
            showToast('Velocidad: ' + spd + 'x', '⚡');
        }

        // ==========================================
        // ADJUNTOS: IMÁGENES, DOCUMENTOS Y VOZ
        // ==========================================
        function onFileSelected(event) {
            const file = event.target.files[0];
            if (!file) return;

            const reader = new FileReader();
            reader.onload = function(e) {
                let type = "doc";
                if (file.type.startsWith("image/")) type = "image";
                else if (file.type.startsWith("audio/")) type = "audio";

                selectedAttachment = {
                    name: file.name,
                    type: type,
                    data: e.target.result
                };

                const icon = type === 'image' ? '🖼️' : (type === 'audio' ? '🎵' : '📄');
                document.getElementById('previewText').innerText = icon + ' ' + file.name + ' (' + Math.round(file.size/1024) + ' KB)';
                document.getElementById('attachmentPreview').style.display = 'flex';
                showToast("Archivo adjunto listo", "📎");
            };
            reader.readAsDataURL(file);
        }

        function clearAttachment() {
            selectedAttachment = null;
            document.getElementById('attachmentPreview').style.display = 'none';
            document.getElementById('fileInput').value = '';
        }

        function toggleVoiceRecording() {
            if (!isRecording) {
                if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
                    showToast("Tu navegador no soporta grabación directa", "⚠️");
                    return;
                }
                navigator.mediaDevices.getUserMedia({ audio: true })
                    .then(stream => {
                        mediaRecorder = new MediaRecorder(stream);
                        audioChunks = [];
                        mediaRecorder.ondataavailable = e => audioChunks.push(e.data);
                        mediaRecorder.onstop = () => {
                            const blob = new Blob(audioChunks, { type: 'audio/webm' });
                            const reader = new FileReader();
                            reader.onloadend = () => {
                                selectedAttachment = {
                                    name: "nota_de_voz_" + Date.now() + ".webm",
                                    type: "audio",
                                    data: reader.result
                                };
                                document.getElementById('previewText').innerText = '🎙️ Nota de voz grabada (' + Math.round(blob.size/1024) + ' KB)';
                                document.getElementById('attachmentPreview').style.display = 'flex';
                                showToast("Nota de voz grabada", "🎙️");
                            };
                            reader.readAsDataURL(blob);
                        };
                        mediaRecorder.start();
                        isRecording = true;
                        document.getElementById('btnRecordVoice').classList.add('active-record');
                        document.getElementById('recordLabel').innerText = "Detener (Grabando...)";
                        document.getElementById('recordIcon').innerText = "⏹️";
                    })
                    .catch(err => {
                        showToast("Permiso de micrófono denegado", "❌");
                    });
            } else {
                if (mediaRecorder) mediaRecorder.stop();
                isRecording = false;
                document.getElementById('btnRecordVoice').classList.remove('active-record');
                document.getElementById('recordLabel').innerText = "Grabar Audio";
                document.getElementById('recordIcon').innerText = "🎙️";
            }
        }

        // ==========================================
        // ENVIAR MENSAJE & MULTIMEDIA
        // ==========================================
        function sendMessage() {
            const txt = document.getElementById('txtMessage').value.trim();
            if (!txt && !selectedAttachment) {
                showToast("Escribe algo o adjunta un archivo", "⚠️");
                return;
            }

            const mode = document.querySelector('input[name="sendMode"]:checked').value;
            const audioTarget = document.querySelector('input[name="audioTarget"]:checked').value;
            const btn = document.getElementById('btnSend');
            btn.disabled = true;
            btn.innerHTML = '<span>⏳ Enviando...</span>';

            fetch('/api/send_message', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({
                    message: txt,
                    mode: mode,
                    audio_target: audioTarget,
                    attachment: selectedAttachment
                })
            })
            .then(r => r.json())
            .then(d => {
                btn.disabled = false;
                btn.innerHTML = '<span>🚀 Enviar a Antigravity</span>';
                if (d.status === 'ok') {
                    showToast(d.msg || "¡Enviado con éxito!", "✅");
                    document.getElementById('txtMessage').value = '';
                    clearAttachment();
                    loadRecentPrompts();
                    setTimeout(() => {
                        switchTab('responses', true);
                    }, 500);
                } else {
                    showToast(d.msg || "Error al procesar", "❌");
                }
                pollAgentStatus();
            })
            .catch(e => {
                btn.disabled = false;
                btn.innerHTML = '<span>🚀 Enviar a Antigravity</span>';
                showToast("Error de conexión", "❌");
                pollAgentStatus();
            });
        }

        // ==========================================
        // INICIALIZACIÓN Y CICLO DE VIDA
        // ==========================================
        // Restaurar ventana/pestaña guardada tras recargar
        const savedTab = localStorage.getItem('active_mobile_tab') || 'send';
        switchTab(savedTab, false);

        // Polling cíclico
        setInterval(pollAgentStatus, 1500);
        setInterval(() => {
            refreshStatus();
            loadHistoryData(true);
            loadRecentPrompts();
        }, 2500);

        // Carga inicial inmediata
        pollAgentStatus();
        refreshStatus();
        loadHistoryData(false);
        loadRecentPrompts();
    </script>
</body>
</html>
"""

# ==============================================================================
# HTTP REQUEST HANDLER
# ==============================================================================
class MobileHubHandler(http.server.BaseHTTPRequestHandler):
    def do_HEAD(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/api/latest_audio", "/api/get_history_audio"):
            qs = urllib.parse.parse_qs(parsed.query)
            item_id = int(qs.get("id", [0])[0]) if "id" in qs else None
            audio_path = LATEST_AUDIO_FILE
            if item_id:
                audio_path = os.path.join(CACHE_AUDIOS, f"resp_{item_id}.wav")

            if os.path.exists(audio_path):
                size = os.path.getsize(audio_path)
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(size))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                return
        self.send_response(200)
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(HTML_MOBILE.encode("utf-8"))
        elif parsed.path == "/api/status":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            status = get_audio_status()
            self.wfile.write(json.dumps(status).encode("utf-8"))
        elif parsed.path == "/api/responses_history":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            hist = get_responses_history()
            self.wfile.write(json.dumps(hist).encode("utf-8"))
        elif parsed.path == "/api/latest_response":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            hist = get_responses_history()
            last_item = hist[-1] if hist else {"text": "Sin respuestas", "markdown": "Sin respuestas"}
            self.wfile.write(json.dumps(last_item).encode("utf-8"))
        elif parsed.path == "/api/latest_audio":
            if os.path.exists(LATEST_AUDIO_FILE):
                size = os.path.getsize(LATEST_AUDIO_FILE)
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(size))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                with open(LATEST_AUDIO_FILE, "rb") as f:
                    self.wfile.write(f.read())
            else:
                self.send_response(404)
                self.end_headers()
        elif parsed.path == "/api/recent_prompts":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            prompts = get_recent_prompts()
            self.wfile.write(json.dumps(prompts, ensure_ascii=False).encode("utf-8"))
        elif parsed.path == "/api/agent_status":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            st = get_agent_status()
            self.wfile.write(json.dumps(st).encode("utf-8"))
        elif parsed.path == "/api/get_history_audio":
            qs = urllib.parse.parse_qs(parsed.query)
            item_id = int(qs.get("id", [0])[0])
            audio_path = os.path.join(CACHE_AUDIOS, f"resp_{item_id}.wav")
            if not os.path.exists(audio_path):
                hist = get_responses_history()
                if hist and item_id == hist[-1]["id"]:
                    audio_path = LATEST_AUDIO_FILE
            
            if os.path.exists(audio_path):
                size = os.path.getsize(audio_path)
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(size))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                with open(audio_path, "rb") as f:
                    self.wfile.write(f.read())
            else:
                self.send_response(404)
                self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
        try:
            data = json.loads(body)
        except Exception:
            data = {}

        if parsed.path == "/api/set_master":
            vol = data.get("volume", 100)
            set_master_vol(vol)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
        elif parsed.path == "/api/set_music":
            vol = data.get("volume", 18)
            if reproducir_musica:
                reproducir_musica.set_volume(vol)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
        elif parsed.path == "/api/set_di":
            vol = data.get("volume", 100)
            set_di_volume(vol)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
        elif parsed.path == "/api/music_ctrl":
            qs = urllib.parse.parse_qs(parsed.query)
            cmd = qs.get("cmd", ["toggle"])[0]
            if reproducir_musica:
                if cmd == "toggle": reproducir_musica.toggle_pause()
                elif cmd == "next": reproducir_musica.next_track()
                elif cmd == "prev": reproducir_musica.prev_track()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
        elif parsed.path == "/api/set_preset":
            p = data.get("preset", "calle")
            if p == "calle":
                set_master_vol(170)
                if reproducir_musica: reproducir_musica.set_volume(18)
                set_di_volume(100)
                save_preset_config({"preset": "calle", "target_music": 18, "target_di": 100})
            else:
                set_master_vol(100)
                if reproducir_musica: reproducir_musica.set_volume(28)
                set_di_volume(60)
                save_preset_config({"preset": "normal", "target_music": 28, "target_di": 60})
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
        elif parsed.path == "/api/set_mobile_config":
            cfg = load_mobile_config()
            cfg.update(data)
            save_mobile_config(cfg)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
        elif parsed.path == "/api/play_audio_on_laptop":
            item_id = int(data.get("id", 0))
            audio_path = os.path.join(CACHE_AUDIOS, f"resp_{item_id}.wav")
            if not os.path.exists(audio_path):
                hist = get_responses_history()
                if hist and item_id == hist[-1]["id"]:
                    audio_path = LATEST_AUDIO_FILE
            
            if not os.path.exists(audio_path):
                # Generar si no existe
                ok, gen_path = generate_audio_for_entry(item_id, engine="edge")
                if ok: audio_path = gen_path
                else:
                    self.send_response(400)
                    self.end_headers()
                    self.wfile.write(b'{"status":"error","msg":"No se pudo generar el audio"}')
                    return

            ok, res_msg = play_audio_file_on_laptop(audio_path)
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"status": "ok" if ok else "error", "msg": res_msg}).encode("utf-8"))
        elif parsed.path == "/api/convert_audio":
            item_id = int(data.get("id", 0))
            engine = data.get("engine", "edge")
            ok, res = generate_audio_for_entry(item_id, engine=engine)
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"status": "ok" if ok else "error", "msg": res}).encode("utf-8"))
        elif parsed.path == "/api/ai_audio_ctrl":
            qs = urllib.parse.parse_qs(parsed.query)
            cmd = qs.get("cmd", ["toggle"])[0] if "cmd" in qs else data.get("cmd", "toggle")
            res = control_laptop_di(cmd)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(res).encode("utf-8"))
        elif parsed.path == "/api/agent_status":
            state = data.get("state", "WORKING")
            task = data.get("task")
            action = data.get("action")
            action_status = data.get("status", "COMPLETED")
            st = set_agent_status(state, task=task, action_name=action, action_status=action_status)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(st).encode("utf-8"))
        elif parsed.path == "/api/send_message":
            msg = data.get("message", "").strip()
            mode = data.get("mode", "screen")
            audio_target = data.get("audio_target", "both")
            attachment = data.get("attachment")

            saved_attachment_path = None
            if attachment and attachment.get("data"):
                try:
                    att_name = attachment.get("name", f"file_{int(time.time())}")
                    att_type = attachment.get("type", "doc")
                    b64_data = attachment["data"].split(",")[-1]
                    raw_bytes = base64.b64decode(b64_data)

                    folder = DOC_UPLOADS
                    if att_type == "image": folder = IMAGE_UPLOADS
                    elif att_type == "audio": folder = AUDIO_UPLOADS

                    saved_attachment_path = os.path.join(folder, att_name)
                    with open(saved_attachment_path, "wb") as f:
                        f.write(raw_bytes)
                except Exception as e:
                    print("Error guardando adjunto:", e)

            final_text = msg
            if saved_attachment_path:
                adj_desc = f" [Adjunto ({attachment.get('type')}): {saved_attachment_path}]"
                final_text = (final_text + adj_desc) if final_text else f"[Archivo adjunto: {saved_attachment_path}]"

            set_agent_status("WORKING", task=f"Procesando: {msg[:25]}", action_name=f"Mensaje recibido ({mode})")

            timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
            try:
                with open(MOBILE_MESSAGES_FILE, "a", encoding="utf-8") as f:
                    f.write(f"[{timestamp}] [MODO:{mode}] [AUDIO:{audio_target}] {final_text}\n")
            except Exception as e:
                print(e)

            if mode == "screen":
                ok, res_msg = type_on_screen(final_text)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"status": "ok" if ok else "error", "msg": res_msg}).encode("utf-8"))
            elif mode == "agy_bg":
                run_agy_background_task(final_text, audio_target)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"status":"ok","msg":"Ejecutando en AGY silencioso en segundo plano..."}')
            else:
                notify_laptop("📱 Mensaje / Adjunto Móvil", final_text[:80])
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"status":"ok","msg":"Mensaje y adjunto guardados en cola"}')
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass

class ThreadedTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

def run():
    server = ThreadedTCPServer(("0.0.0.0", PORT), MobileHubHandler)
    print(f"Antigravity Mobile Hub Pro corriendo en http://0.0.0.0:{PORT}")
    server.serve_forever()

if __name__ == "__main__":
    run()

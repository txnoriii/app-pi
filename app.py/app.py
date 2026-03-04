from flask import Flask, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
import requests
import json
import os
import logging
from datetime import datetime
import platform

# ===============================
# ⚙️ CONFIGURACIÓN
# ===============================

app = Flask(__name__, static_folder="static")

# ===============================
# 🔒 CORS MANUAL (sin librería)
# ===============================

@app.after_request
def agregar_cors(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response

@app.route("/dashboard")
def dashboard():
    return app.send_static_file("dashboard.html")

# Rate limiting — máximo 30 peticiones por minuto por IP
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["30 per minute"],
    storage_uri="memory://"
)

# Logging seguro (no imprime datos sensibles)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)

# Rutas de archivos
LOCAL_FILE  = "data/local_data.json"
EXTERNAL_FILE = "data/external_data.json"

# Crear carpeta data si no existe
os.makedirs("data", exist_ok=True)

# Timeout para requests externos (segundos)
REQUEST_TIMEOUT = 5


# ===============================
# 🔧 UTILIDADES
# ===============================

def guardar_datos(ruta: str, datos: list) -> None:
    """Guarda lista de datos en archivo JSON de forma segura."""
    try:
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(datos, f, indent=4, ensure_ascii=False)
    except OSError as e:
        logger.error(f"Error guardando datos en {ruta}: {e}")
        raise


def leer_datos(ruta: str) -> list:
    """Lee datos desde archivo JSON. Retorna lista vacía si no existe."""
    if not os.path.exists(ruta):
        return []
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        logger.error(f"Error leyendo {ruta}: {e}")
        return []


def anonimizar_ip(ip: str) -> str:
    """
    Anonimiza la IP del cliente para no guardar datos personales.
    Ejemplo: 192.168.1.100 → 192.168.1.xxx
    """
    if not ip:
        return "desconocida"
    partes = ip.split(".")
    if len(partes) == 4:
        return f"{partes[0]}.{partes[1]}.{partes[2]}.xxx"
    return "anonimizada"


def fetch_externo(url: str) -> dict:
    """
    Realiza petición GET a URL externa con timeout y manejo de errores.
    Lanza excepción si falla.
    """
    try:
        respuesta = requests.get(url, timeout=REQUEST_TIMEOUT)
        respuesta.raise_for_status()  # Lanza error si status >= 400
        return respuesta.json()
    except requests.exceptions.Timeout:
        raise RuntimeError(f"Timeout al conectar con {url}")
    except requests.exceptions.ConnectionError:
        raise RuntimeError(f"No se pudo conectar con {url}")
    except requests.exceptions.HTTPError as e:
        raise RuntimeError(f"Error HTTP desde {url}: {e}")
    except ValueError:
        raise RuntimeError(f"Respuesta inválida (no es JSON) desde {url}")


# ===============================
# 🏠 INICIO
# ===============================

@app.route("/")
def inicio():
    return jsonify({
        "status": "ok",
        "mensaje": "Servidor activo 🚀",
        "version": "1.0.0"
    })


# ===============================
# 🔹 PRECIO DE BITCOIN (CoinGecko)
# ===============================

@app.route("/precio_bitcoin")
@limiter.limit("10 per minute")
def precio_bitcoin():
    """Obtiene el precio actual de Bitcoin desde CoinGecko."""
    try:
        datos = fetch_externo(
            "https://api.coingecko.com/api/v3/simple/price"
            "?ids=bitcoin&vs_currencies=usd"
        )
        return jsonify({
            "status": "ok",
            "fuente": "coingecko.com",
            "datos": datos
        })
    except RuntimeError as e:
        logger.warning(f"/precio_bitcoin error: {e}")
        return jsonify({"status": "error", "mensaje": str(e)}), 502


# ===============================
# 🔹 DATOS LOCALES
# ===============================

@app.route("/guardar_local", methods=["POST"])
@limiter.limit("20 per minute")
def guardar_local():
    """
    Guarda un registro local con metadata del acceso.
    Usa POST para no exponer datos en URL.
    """
    try:
        datos_locales = leer_datos(LOCAL_FILE)

        nuevo_dato = {
            "fecha": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "ip_cliente": anonimizar_ip(request.remote_addr),  # IP anonimizada
            "sistema_operativo": platform.system(),
            "mensaje": "Acceso al servidor local"
        }

        datos_locales.append(nuevo_dato)
        guardar_datos(LOCAL_FILE, datos_locales)

        logger.info(f"Dato local guardado — IP anonimizada: {nuevo_dato['ip_cliente']}")

        return jsonify({
            "status": "ok",
            "mensaje": "Dato local guardado",
            "dato": nuevo_dato
        }), 201

    except Exception as e:
        logger.error(f"/guardar_local error: {e}")
        return jsonify({"status": "error", "mensaje": "Error interno"}), 500


@app.route("/ver_local")
@limiter.limit("30 per minute")
def ver_local():
    """Retorna todos los datos locales guardados."""
    return jsonify({
        "status": "ok",
        "total": len(leer_datos(LOCAL_FILE)),
        "datos": leer_datos(LOCAL_FILE)
    })


# ===============================
# 🔹 DATOS EXTERNOS (CoinDesk)
# ===============================

@app.route("/guardar_externo", methods=["POST"])
@limiter.limit("10 per minute")
def guardar_externo():
    """
    Obtiene datos de API externa y los persiste localmente.
    Usa POST para operaciones que modifican estado.
    """
    try:
        datos_externos = leer_datos(EXTERNAL_FILE)

        api_data = fetch_externo(
            "https://api.coindesk.com/v1/bpi/currentprice.json"
        )

        nuevo_dato = {
            "fecha": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "origen": "api.coindesk.com",
            "datos": api_data
        }

        datos_externos.append(nuevo_dato)
        guardar_datos(EXTERNAL_FILE, datos_externos)

        logger.info("Dato externo de CoinDesk guardado correctamente")

        return jsonify({
            "status": "ok",
            "mensaje": "Dato externo guardado",
            "dato": nuevo_dato
        }), 201

    except RuntimeError as e:
        logger.warning(f"/guardar_externo error de API: {e}")
        return jsonify({"status": "error", "mensaje": str(e)}), 502
    except Exception as e:
        logger.error(f"/guardar_externo error interno: {e}")
        return jsonify({"status": "error", "mensaje": "Error interno"}), 500


@app.route("/ver_externo")
@limiter.limit("30 per minute")
def ver_externo():
    """Retorna todos los datos externos guardados."""
    return jsonify({
        "status": "ok",
        "total": len(leer_datos(EXTERNAL_FILE)),
        "datos": leer_datos(EXTERNAL_FILE)
    })


# ===============================
# 🔒 MANEJO GLOBAL DE ERRORES
# ===============================

@app.errorhandler(404)
def no_encontrado(e):
    return jsonify({"status": "error", "mensaje": "Ruta no encontrada"}), 404


@app.errorhandler(405)
def metodo_no_permitido(e):
    return jsonify({"status": "error", "mensaje": "Método HTTP no permitido"}), 405


@app.errorhandler(429)
def demasiadas_peticiones(e):
    return jsonify({"status": "error", "mensaje": "Demasiadas peticiones, espera un momento"}), 429


@app.errorhandler(500)
def error_interno(e):
    logger.error(f"Error 500: {e}")
    # Nunca exponer detalle del error al cliente
    return jsonify({"status": "error", "mensaje": "Error interno del servidor"}), 500


# ===============================
# 🚀 ARRANQUE
# ===============================

if __name__ == "__main__":
    # ⚠️ debug=False siempre en producción
    # Para producción usar: gunicorn app:app
     # Railway inyecta el puerto via variable de entorno PORT
    port = int(os.environ.get("PORT", 5000))
    app.run(
        debug=False,
        host="0.0.0.0",
        port=port
    )
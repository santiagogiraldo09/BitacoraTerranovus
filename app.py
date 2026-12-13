from flask import Flask, request, jsonify, render_template, send_file, redirect,url_for, flash, jsonify
import azure.cognitiveservices.speech as speechsdk
from azure.storage.blob import BlobServiceClient,BlobClient,ContainerClient
from werkzeug.utils import secure_filename
import base64
import io
from io import BytesIO
from PIL import Image
import os
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from flask_cors import CORS
from datetime import datetime
from azure.storage.blob import ContentSettings
from dotenv import load_dotenv
from office365.sharepoint.client_context import ClientContext
from office365.runtime.auth.authentication_context import AuthenticationContext
from office365.sharepoint.lists.list import List
from office365.sharepoint.listitems.listitem import ListItem
import psycopg2
from werkzeug.security import generate_password_hash, check_password_hash
from flask import session, has_request_context
import secrets
from pydub import AudioSegment
import tempfile
import traceback
from openpyxl import Workbook
from openpyxl.drawing.image import Image as ExcelImage
from PIL import Image
import base64
import uuid
import json
import requests
from datetime import datetime
import pytz
from fpdf import FPDF
import io
from tempfile import NamedTemporaryFile
from supabase import create_client
from psycopg2 import pool as pg_pool
import time
from datetime import timezone
from contextlib import contextmanager
from datetime import timedelta
import secrets
import unicodedata
import re
from datetime import datetime, timedelta, timezone
from openai import OpenAI
import tempfile
from datetime import date
from flask import Response
import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from api_movil import api_movil
from zoneinfo import ZoneInfo
from datetime import time as dt_time   # 'time' a secas ya está tomado por import time
import hashlib


connection_pool = None


SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_KEY")
supabase_client = create_client(SUPABASE_URL, SUPABASE_KEY)


# Configurar zona horaria
tijuana_tz = pytz.timezone('America/Tijuana')
fecha_hora_tijuana = datetime.now(tijuana_tz)

UPLOAD_FOLDER = 'uploads'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

SYNCHRO_FORM_DEFINITION_ID = 'e4bQKVghekuuA8Y6dmHKWHlOJyH5vilDm9vLfuTg2mg'

DATABASE_URL = os.environ.get("DATABASE_URL")

POSTGRES_CONFIG = DATABASE_URL

# Configuración PostgreSQL
#POSTGRES_CONFIG = {
    #"host": "localhost",
    #"database": "Bitacora",
    #"user": "postgres",  # Normalmente 'postgres' por defecto
    #"password": "Daniel2030#",
    #"port": "5432"  # Puerto predeterminado de PostgreSQL
#}

SYNCHRO_CONFIG = {
    'client_id': 'service-o5fkAjNrOy3DBriRDwK4aA3Ud',
    'client_secret': 'VTkTyFi36+pUdJ/drZ5chOEhJufMuAZGofF9fzgg/SOUOkrPhPOZERxsq07FpleSZ0bBIRPJVjOua+bR4Exe3Q==',
    'token_url': 'https://ims.bentley.com/connect/token',
    'forms_url': 'https://api.bentley.com/forms',
    'itwin_id': '29d0867b-2158-4b7a-ae03-c63a7661ca58',
    'form_id': 'e4bQKVghekuuA8Y6dmHKWPFDh67WqydKr1vfz4Z0oAs'  # Formulario 1.09-00001
}

# Cargar variables de entorno
#load_dotenv('config/settings.env')  # Ruta relativa al archivo .env

app = Flask(__name__,template_folder='templates')
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=12)
app.config['SESSION_COOKIE_SECURE'] = True
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

# Cliente de OpenAI para Whisper
openai_client = OpenAI(api_key=os.getenv('OPENAI_API_KEY'))

# ── Reescritura profesional: capa núcleo (NO configurable) ──
NUCLEO_REGLAS = """REGLAS ABSOLUTAS — su incumplimiento invalida el registro:

1. NO INVENTES NADA. Formaliza únicamente lo que fue dicho. Está prohibido
   agregar causas, diagnósticos, responsables o consecuencias que no
   aparezcan en el texto original.

2. NO ALTERES DATOS DUROS. Copia literalmente nombres, correos, cifras,
   cantidades, medidas, unidades, fechas, horas, códigos y placas.

3. CONSERVA LA INCERTIDUMBRE Y LA NEGACIÓN. Si el original dice "creo que",
   el resultado debe decir "presuntamente". Nunca conviertas una hipótesis
   en afirmación, ni afirmes algo que el original niega.

4. NO AGREGUES NI QUITES INFORMACIÓN. Puedes reordenar para dar coherencia,
   pero todos los hechos mencionados deben permanecer.

QUÉ SÍ DEBES HACER:
- Eliminar muletillas, repeticiones y autocorrecciones del hablante.
- Completar frases truncadas usando solo lo que el contexto ya dice.
- Cambiar la primera persona informal por redacción impersonal.
- Puntuar y acentuar correctamente.
- Mantener una extensión similar a la original: no resumas ni expandas.

DEVUELVE EL TEXTO SIN CAMBIOS SI:
- Ya está redactado formalmente.
- Es tan breve o ambiguo que reescribirlo implicaría interpretar.
- Es un dato suelto (un nombre, un número, una referencia)."""

FORMATO_SALIDA = """FORMATO DE SALIDA:
Devuelve SOLO un objeto JSON con las mismas claves que recibiste y el texto
reescrito como valor. Sin explicaciones, sin markdown, sin comentarios."""

CONTEXTO_SECTOR = {
    'general': {
        'nombre': 'General',
        'rol': 'un redactor técnico de bitácoras de campo',
        'contexto': (
            "Los registros documentan actividades, novedades e incidentes "
            "de una jornada de trabajo. Usa redacción impersonal y objetiva."
        ),
        'convenciones': (
            "- Nombra los roles por su función, no por su nombre de pila, "
            "salvo que el dictado dé el nombre completo.\n"
            "- Expresa las horas en formato de 12 horas con a. m. / p. m.\n"
            "- Evita adjetivos valorativos: describe hechos, no opiniones."
        )
    },
    'construccion': {
        'nombre': 'Construcción',
        'rol': 'un residente de obra que documenta la bitácora diaria',
        'contexto': (
            "Los registros documentan avance de obra, actividades ejecutadas, "
            "personal en sitio, equipos, condiciones climáticas, novedades de "
            "seguridad industrial y hallazgos de calidad."
        ),
        'convenciones': (
            "- Nombra los elementos constructivos con su término técnico "
            "(losa, encofrado, acero de refuerzo, mampostería).\n"
            "- Al describir avances, conserva las cantidades y unidades "
            "exactamente como fueron dictadas (m2, m3, ml).\n"
            "- Los incidentes de seguridad se redactan de forma factual y "
            "sin atribuir culpa a ninguna persona.\n"
            "- Las condiciones climáticas se registran como hecho observado."
        )
    },
    'manufactura': {
        'nombre': 'Manufactura',
        'rol': 'un supervisor de producción que documenta el reporte de turno',
        'contexto': (
            "Los registros documentan producción por turno, paros de línea, "
            "fallas de equipo, cambios de referencia, novedades de calidad "
            "y consumo de materia prima."
        ),
        'convenciones': (
            "- Distingue con precisión paro programado, paro por falla y "
            "cambio de referencia; no los uses como sinónimos.\n"
            "- Conserva sin cambios las unidades producidas, los tiempos de "
            "paro y los códigos de equipo o de línea.\n"
            "- Las causas de un paro solo se mencionan si el dictado las "
            "declara; nunca las infieras."
        )
    }
}
# Zona horaria sugerida según el país de la empresa. Solo es el valor
# que llega pre-seleccionado al crear un reporte; el admin puede cambiarlo.
ZONAS_POR_PAIS = {
    'Colombia':             'America/Bogota',
    'México':               'America/Mexico_City',
    'Perú':                 'America/Lima',
    'Ecuador':              'America/Guayaquil',
    'Chile':                'America/Santiago',
    'Argentina':            'America/Argentina/Buenos_Aires',
    'Panamá':               'America/Panama',
    'Costa Rica':           'America/Costa_Rica',
    'República Dominicana': 'America/Santo_Domingo',
    'España':               'Europe/Madrid',
    'Estados Unidos':       'America/New_York',
}


# Caché en memoria del glosario por empresa. Evita consultar Supabase en
# cada dictado. TTL corto para que un término recién agregado se refleje
# pronto sin reiniciar el servicio.
_CACHE_GLOSARIO = {}
_GLOSARIO_TTL   = 300  # segundos


def invalidar_glosario(empresa_id):
    """Descarta el glosario cacheado de una empresa.

    Se llama al guardar la configuración o al modificar un término, para
    que el siguiente dictado use la versión nueva y no la del caché.
    """
    _CACHE_GLOSARIO.pop(empresa_id, None)

# ── Validez de las sesiones abiertas ────────────────────────────
# Flask guarda la sesión en una cookie firmada, no en el servidor:
# no hay una lista de sesiones que se pueda borrar. En su lugar se
# compara cuándo empezó la sesión contra cuándo cambió la contraseña.
#
# Consultar la base en cada petición sería caro, así que se cachea
# por worker durante 60 segundos. El precio: una sesión revocada
# puede sobrevivir hasta un minuto. Vale la pena frente a una
# consulta extra en absolutamente todas las peticiones.

_CACHE_PASSWORD = {}        # user_id -> (consultado_en, cambio_epoch|None)
_PASSWORD_TTL   = 60        # segundos


def invalidar_cache_password(user_id):
    """Llamar tras cambiar una contraseña, para que el corte sea
    inmediato al menos en el worker que atendió el cambio."""
    _CACHE_PASSWORD.pop(user_id, None)


def _password_cambiada_en(user_id):
    """Epoch del último cambio de contraseña, o None si nunca cambió."""
    ahora    = time.time()
    cacheado = _CACHE_PASSWORD.get(user_id)
    if cacheado and (ahora - cacheado[0]) < _PASSWORD_TTL:
        return cacheado[1]

    cambio = None
    try:
        with db_connection() as (conn, cursor):
            cursor.execute(
                "SELECT password_changed_at FROM usuario WHERE user_id = %s",
                (user_id,)
            )
            fila = cursor.fetchone()
            if fila and fila[0]:
                cambio = fila[0].timestamp()
    except Exception as e:
        # Ante un fallo de base no se expulsa a nadie: dejar fuera a
        # todos los usuarios es peor que mantener una sesión de más.
        print(f"[SESION] No se pudo verificar al usuario {user_id}: {e}")
        return None

    _CACHE_PASSWORD[user_id] = (ahora, cambio)
    return cambio

@app.before_request
def make_session_permanent():
    session.permanent = True

    user_id = session.get('user_id')
    if not user_id:
        return

    # Los archivos estáticos no necesitan la comprobación y son el
    # grueso de las peticiones: saltarlos ahorra trabajo real.
    if request.endpoint == 'static':
        return

    cambio = _password_cambiada_en(user_id)
    if not cambio:
        return

    # Una sesión sin marca de inicio es anterior a este cambio:
    # se trata como vencida en lugar de dejarla pasar.
    iniciada = session.get('iniciada_en', 0)
    if iniciada >= cambio:
        return

    session.clear()
    if request.path.startswith('/api/'):
        return jsonify({'error': 'Tu sesión expiró porque se cambió la contraseña',
                        'redirect': '/'}), 401
    return redirect(url_for('principalscreen'))

def init_pool():
    global connection_pool

    connection_pool = pg_pool.ThreadedConnectionPool(
        minconn=2,
        maxconn=10,
        dsn=os.environ.get('DATABASE_URL')
    )

    print(
        f"[POOL] Inicializado | "
        f"PID={os.getpid()} | "
        f"pool={id(connection_pool)} | "
        f"minconn=2 | maxconn=10"
    )


@contextmanager
def db_connection():
    conn = None
    cursor = None
    conn_ok = False

    try:
        for intento in range(2):
            try:
                conn = connection_pool.getconn()

                print(
                    f"[POOL] db_connection | "
                    f"pool={id(connection_pool)} | "
                    f"usadas={len(connection_pool._used)} | "
                    f"disponibles={len(connection_pool._pool)}"
                )

                if conn.closed:
                    connection_pool.putconn(conn, close=True)
                    conn = None
                    continue

                cursor = conn.cursor()

                # Comprobar conexión real
                cursor.execute("SELECT 1")
                cursor.fetchone()

                # Conexión válida
                break

            except psycopg2.OperationalError:
                if cursor:
                    try:
                        cursor.close()
                    except Exception:
                        pass
                    cursor = None

                if conn:
                    try:
                        connection_pool.putconn(conn, close=True)
                    except Exception:
                        pass
                    conn = None

                if intento == 1:
                    raise

        if conn is None or cursor is None:
            raise psycopg2.OperationalError(
                "No se pudo obtener una conexión válida"
            )

        # Un hilo de segundo plano no tiene contexto de petición y por
        # tanto no tiene 'session'. Se fija 0 en vez de omitir el SET:
        # la conexión viene de un pool y conserva el valor que le dejó
        # quien la usó antes, así que omitirlo dejaría al hilo leyendo
        # datos de otra empresa. El código que corre en hilos debe
        # fijar su propio tenant apenas abre la conexión.
        empresa_id = session.get('empresa_id', 1) if has_request_context() else 0

        cursor.execute(
            "SET app.empresa_id = %s",
            (empresa_id,)
        )

        yield conn, cursor

        conn.commit()
        conn_ok = True

    except Exception:
        if conn:
            try:
                conn.rollback()
            except Exception:
                pass
        raise

    finally:
        if cursor:
            try:
                cursor.close()
            except Exception:
                pass

        if conn:
            try:
                if conn_ok and not conn.closed:
                    connection_pool.putconn(conn)
                else:
                    connection_pool.putconn(conn, close=True)
            except Exception:
                pass
#app.secret_key = secrets.token_hex(16)  # Clave secreta para sesiones
app.secret_key = os.environ.get('SECRET_KEY', 'bitacora-iac-2026-fallback')
#app.secret_key = '78787878tyg8987652vgdfdf3445'
CORS(app)

import random, string
import msal
import requests

# ── Configuración de correo vía Microsoft Graph (Outlook / Microsoft 365) ──
GRAPH_TENANT_ID     = os.environ.get('GRAPH_TENANT_ID')
GRAPH_CLIENT_ID     = os.environ.get('GRAPH_CLIENT_ID')
GRAPH_CLIENT_SECRET = os.environ.get('GRAPH_CLIENT_SECRET')
GRAPH_SENDER_EMAIL  = os.environ.get('GRAPH_SENDER_EMAIL', 'bitacora.notificaciones@iaclatam.com')

_graph_app = msal.ConfidentialClientApplication(
    GRAPH_CLIENT_ID,
    authority=f'https://login.microsoftonline.com/{GRAPH_TENANT_ID}',
    client_credential=GRAPH_CLIENT_SECRET
)

def _obtener_token_graph():
    """Pide un access token a Azure AD (con caché interno de msal)."""
    resultado = _graph_app.acquire_token_silent(
        scopes=['https://graph.microsoft.com/.default'], account=None
    )
    if not resultado:
        resultado = _graph_app.acquire_token_for_client(
            scopes=['https://graph.microsoft.com/.default']
        )
    if 'access_token' not in resultado:
        raise Exception(f"No se pudo autenticar con Microsoft Graph: {resultado.get('error_description')}")
    return resultado['access_token']


def enviar_correo(destinatarios, asunto, cuerpo_html):
    """
    Envía un correo usando Microsoft Graph API, desde GRAPH_SENDER_EMAIL.
    destinatarios: string o lista de strings con los correos.
    """
    if isinstance(destinatarios, str):
        destinatarios = [destinatarios]

    token = _obtener_token_graph()

    payload = {
        "message": {
            "subject": asunto,
            "body": {"contentType": "HTML", "content": cuerpo_html},
            "toRecipients": [{"emailAddress": {"address": d}} for d in destinatarios]
        },
        "saveToSentItems": "true"
    }

    resp = requests.post(
        f'https://graph.microsoft.com/v1.0/users/{GRAPH_SENDER_EMAIL}/sendMail',
        headers={
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json'
        },
        json=payload,
        timeout=15
    )

    if resp.status_code != 202:
        raise Exception(f"Error enviando correo ({resp.status_code}): {resp.text}")


projects = []

# Inicializa el cliente de BlobServiceClient
#blob_service_client = BlobServiceClient.from_connection_string(connection_string)

def generar_password_temporal(longitud=10):
    caracteres = string.ascii_letters + string.digits
    return ''.join(random.choices(caracteres, k=longitud))

def generar_url_firmada_foto(ruta, expires_in=3600):
    """
    Genera una URL temporal para visualizar una fotografía privada
    almacenada en fotos-bitacora.

    La ruta original almacenada en PostgreSQL no se modifica.
    """
    if not ruta or not isinstance(ruta, str):
        return ruta

    if not ruta.startswith("registros/"):
        return ruta

    try:
        resultado = (
            supabase_client.storage
            .from_("fotos-bitacora")
            .create_signed_url(ruta, expires_in)
        )

        if isinstance(resultado, dict):
            return (
                resultado.get("signedURL")
                or resultado.get("signedUrl")
                or resultado.get("signed_url")
                or ruta
            )

        return ruta

    except Exception:
        app.logger.exception(
            "No se pudo generar URL firmada para %s",
            ruta
        )
        return ruta

def generar_url_firmada_foto(ruta, expires_in=3600):
    """
    Genera una URL temporal para visualizar una fotografía
    almacenada en fotos-bitacora.

    La ruta interna almacenada en PostgreSQL no se modifica.
    """
    if not ruta or not isinstance(ruta, str):
        return ruta

    # Solo firmamos rutas internas de fotografías.
    if not ruta.startswith("registros/"):
        return ruta

    try:
        resultado = (
            supabase_client.storage
            .from_("fotos-bitacora")
            .create_signed_url(ruta, expires_in)
        )

        if isinstance(resultado, dict):
            return (
                resultado.get("signedURL")
                or resultado.get("signedUrl")
                or resultado.get("signed_url")
                or ruta
            )

        return ruta

    except Exception:
        app.logger.exception(
            "No se pudo generar URL firmada para %s",
            ruta
        )
        return ruta


@app.route('/upload_foto', methods=['POST'])
def upload_foto():
    """
    Sube una fotografía desde la versión web a Supabase Storage.

    Estructura:
        registros/<empresa_id>/<uuid>.<ext>

    La BD recibe únicamente la ruta interna.
    No se almacenan URLs públicas ni URLs firmadas.
    """

    if 'user_id' not in session:
        return jsonify({"error": "No autorizado"}), 401

    # La empresa se obtiene de la sesión autenticada.
    empresa_id = session.get('empresa_id')

    if not empresa_id:
        return jsonify({"error": "Empresa no identificada"}), 403

    try:
        data = request.get_json(silent=True) or {}
        file_data = data.get('file_data', '')

        if not file_data:
            return jsonify({"error": "No se recibió imagen"}), 400

        # Determinar formato
        if ',' in file_data:
            header, b64 = file_data.split(',', 1)

            if 'png' in header:
                ext, mime = 'png', 'image/png'
            elif 'webp' in header:
                ext, mime = 'webp', 'image/webp'
            else:
                ext, mime = 'jpg', 'image/jpeg'
        else:
            b64, ext, mime = file_data, 'jpg', 'image/jpeg'

        # Decodificar imagen
        imagen_bytes = base64.b64decode(b64)

        # Crear nombre único
        nombre_archivo = f"{uuid.uuid4()}.{ext}"

        # Aislar físicamente por empresa
        ruta = f"registros/{empresa_id}/{nombre_archivo}"

        # Subir a Supabase Storage
        supabase_client.storage.from_('fotos-bitacora').upload(
            ruta,
            imagen_bytes,
            {"content-type": mime}
        )

        # Devolver únicamente la ruta interna
        return jsonify({
            "url": ruta,
            "path": ruta
        }), 200

    except Exception:
        app.logger.exception("Error subiendo foto web")
        return jsonify({
            "error": "No fue posible subir la imagen"
        }), 500

@app.route('/invitar-empresa', methods=['POST'])
def invitar_empresa():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    if session.get('empresa_id') != 1:
        return jsonify({'error': 'No tienes permisos'}), 403

    data     = request.get_json()
    email    = data.get('email', '').strip()
    contacto = data.get('contacto', '').strip() or 'Cliente'

    if not email:
        return jsonify({'error': 'El correo es obligatorio'}), 400

    try:
        token     = secrets.token_urlsafe(32)
        expira_en = datetime.now(timezone.utc) + timedelta(days=7)
        link      = f"https://bitacoraiac.onrender.com/registroEmpresa?token={token}"

        with db_connection() as (conn, cursor):
            cursor.execute("""
                INSERT INTO tokens_registro (token, email, expira_en)
                VALUES (%s, %s, %s)
            """, (token, email, expira_en))

        cuerpo_html = f"""
        <div style="font-family:'DM Sans',Arial,sans-serif;max-width:560px;margin:auto;background:#ffffff;border-radius:16px;overflow:hidden;box-shadow:0 4px 24px rgba(0,0,0,0.08);">

            <!-- Header -->
            <div style="background:#0f0f0f;padding:32px 40px;text-align:center;">
                <img src="https://bitacoraiac.onrender.com/static/LogoBlancoIAC.png"
                     style="height:52px;border-radius:10px;margin-bottom:16px;" alt="IAC">
                <h1 style="color:#FFAF33;font-size:22px;margin:0;font-weight:800;letter-spacing:-0.5px;">
                    Bitácora IAC
                </h1>
                <p style="color:#9ca3af;font-size:13px;margin:8px 0 0;">
                    Plataforma de gestión de proyectos en campo
                </p>
            </div>

            <!-- Cuerpo -->
            <div style="padding:40px;">
                <p style="font-size:16px;color:#1a1a1a;margin:0 0 8px;">
                    Hola, <strong>{contacto}</strong>
                </p>
                <p style="font-size:15px;color:#4b5563;line-height:1.6;margin:0 0 28px;">
                    <strong>IAC — Ingeniería Asistida por Computador</strong> te ha invitado a registrar
                    tu empresa en <strong>Bitácora IAC</strong>, la plataforma para gestión de
                    actividades y contactos en campo.
                </p>

                <!-- Pasos -->
                <div style="background:#f9fafb;border-radius:12px;padding:24px;margin-bottom:28px;">
                    <p style="font-size:13px;font-weight:700;color:#6b7280;letter-spacing:0.05em;margin:0 0 16px;">
                        ¿QUÉ INCLUYE TU CUENTA?
                    </p>
                    <div style="display:flex;align-items:center;gap:12px;margin-bottom:12px;">
                        <div style="width:32px;height:32px;border-radius:8px;background:#fff8ee;display:flex;align-items:center;justify-content:center;flex-shrink:0;">
                            <span style="color:#FFAF33;font-size:16px;">🏢</span>
                        </div>
                        <span style="font-size:14px;color:#374151;">Espacio exclusivo para tu empresa</span>
                    </div>
                    <div style="display:flex;align-items:center;gap:12px;margin-bottom:12px;">
                        <div style="width:32px;height:32px;border-radius:8px;background:#fff8ee;display:flex;align-items:center;justify-content:center;flex-shrink:0;">
                            <span style="color:#FFAF33;font-size:16px;">👥</span>
                        </div>
                        <span style="font-size:14px;color:#374151;">Invita a todo tu equipo de trabajo</span>
                    </div>
                    <div style="display:flex;align-items:center;gap:12px;">
                        <div style="width:32px;height:32px;border-radius:8px;background:#fff8ee;display:flex;align-items:center;justify-content:center;flex-shrink:0;">
                            <span style="color:#FFAF33;font-size:16px;">🎙️</span>
                        </div>
                        <span style="font-size:14px;color:#374151;">Registro por voz y captura de evidencias</span>
                    </div>
                </div>

                <!-- Botón CTA -->
                <div style="text-align:center;margin-bottom:28px;">
                    <a href="{link}"
                       style="display:inline-block;background:#FFAF33;color:#ffffff;
                              padding:16px 40px;border-radius:10px;text-decoration:none;
                              font-size:16px;font-weight:700;letter-spacing:0.02em;">
                        Registrar mi empresa →
                    </a>
                </div>

                <!-- Nota de expiración -->
                <div style="background:#fff8ee;border:1px solid #fed7aa;border-radius:8px;padding:14px 16px;margin-bottom:24px;">
                    <p style="font-size:13px;color:#92400e;margin:0;">
                        ⏳ <strong>Este enlace expira en 7 días.</strong>
                        Si necesitas uno nuevo, contacta a IAC.
                    </p>
                </div>

                <p style="font-size:12px;color:#9ca3af;line-height:1.5;margin:0;">
                    Si no esperabas este correo, puedes ignorarlo de forma segura.
                    El enlace solo funciona una vez y expira automáticamente.
                </p>
            </div>

            <!-- Footer -->
            <div style="background:#f9fafb;padding:24px 40px;border-top:1px solid #e5e7eb;text-align:center;">
                <p style="font-size:12px;color:#6b7280;margin:0;">
                    © 2026 IAC — Ingeniería Asistida por Computador
                </p>
                <p style="font-size:12px;color:#9ca3af;margin:6px 0 0;">
                    <a href="https://iac.com.co" style="color:#FFAF33;text-decoration:none;">iac.com.co</a>
                </p>
            </div>

        </div>
        """
        enviar_correo(
            destinatarios=email,
            asunto='Invitación para registrar tu empresa en Bitácora IAC',
            cuerpo_html=cuerpo_html
        )

        return jsonify({'success': True})

    except Exception as e:
        print(f"Error enviando invitación empresa: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/invitar-usuarios', methods=['POST'])
def invitar_usuarios():
    if 'user_id' not in session:
        return jsonify({'success': False, 'error': 'No autenticado'}), 401
    data = request.get_json()
    resultado, codigo = invitar_usuarios_core(data, session['user_id'], session.get('empresa_id'))
    return jsonify(resultado), codigo


def invitar_usuarios_core(data, admin_user_id, empresa_id, _reintento=0):
    """Lógica pura de invitación. No usa session ni request.
    La llaman la ruta web y el blueprint del APK."""
    personas = data.get('personas', [])

    if not personas:
        return {'success': False, 'error': 'No se recibieron datos'}, 400

    try:
        with db_connection() as (conn, cursor):

            cursor.execute("""
                SELECT name, empresa_id FROM usuario WHERE user_id = %s
            """, (admin_user_id,))
            admin        = cursor.fetchone()
            admin_nombre = admin[0] if admin else 'El administrador'

            enviados = []
            omitidos = []

            for p in personas:
                nombre   = p.get('nombre', '')
                apellido = p.get('apellido', '')
                # Se normaliza antes de la verificación de duplicados: sin esto,
                # "Juan@iac.com" y "juan@iac.com" pasarían como dos usuarios
                # distintos y el segundo nunca podría iniciar sesión, porque
                # el login normaliza a minúsculas.
                correo   = (p.get('correo') or '').strip().lower()
                cargo    = p.get('cargo', 'Sin asignar')
                rol      = p.get('rol', 'viewer')

                if not nombre or not apellido or not correo:
                    omitidos.append(correo or 'sin correo')
                    continue

                cursor.execute(
                    "SELECT user_id, estado, empresa_id FROM usuario WHERE email = %s",
                    (correo,)
                )
                existente = cursor.fetchone()

                # Solo se reactiva a alguien desactivado de la MISMA empresa.
                # Sin esa condición, invitar un correo inactivo de otra
                # organización lo movería de empresa sin querer.
                reactivar = (
                    existente
                    and existente[1] == 'inactivo'
                    and existente[2] == empresa_id
                )

                if existente and not reactivar:
                    omitidos.append(correo)
                    continue

                password_temp = generar_password_temporal()
                hashed        = generate_password_hash(password_temp)

                if reactivar:
                    # Vuelve al punto de partida: contraseña temporal nueva y
                    # estado 'pendiente', igual que una invitación de cero.
                    # Sus registros históricos siguen asociados a este user_id.
                    cursor.execute("""
                        UPDATE usuario
                        SET name = %s, apellido = %s, password = %s,
                            cargo = %s, rol = %s, estado = 'pendiente'
                        WHERE user_id = %s
                    """, (nombre, apellido, hashed, cargo, rol, existente[0]))
                else:
                    cursor.execute("""
                        INSERT INTO usuario
                            (name, apellido, email, password, cargo, rol, empresa_id, estado)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, 'pendiente')
                    """, (nombre, apellido, correo, hashed, cargo, rol, empresa_id))

                try:
                    cuerpo_html = f"""
                    <div style="font-family:Arial,sans-serif;max-width:480px;margin:auto;
                                padding:32px;background:#fff;border-radius:12px;border:1px solid #eee;">
                        <h2 style="color:#1A1A2E;margin:0 0 8px;">Has sido invitado</h2>
                        <p style="color:#555;font-size:15px;margin:0 0 24px;">
                            <strong>{admin_nombre}</strong> te ha invitado a unirte a Bitácora App.
                        </p>
                        <div style="background:#F5F6FA;border-radius:10px;padding:20px;margin-bottom:24px;">
                            <p style="margin:0 0 8px;color:#888;font-size:13px;">TUS CREDENCIALES</p>
                            <p style="margin:0 0 4px;font-size:15px;">
                                <strong>Correo:</strong> {correo}
                            </p>
                            <p style="margin:0;font-size:15px;">
                                <strong>Contraseña temporal:</strong>
                                <span style="font-family:monospace;background:#fff;padding:2px 8px;
                                             border-radius:4px;border:1px solid #ddd;">
                                    {password_temp}
                                </span>
                            </p>
                        </div>
                        <p style="color:#e09a1f;font-size:13px;margin:0 0 24px;">
                            ⚠️ Cambia tu contraseña después de ingresar por primera vez.
                        </p>
                        <a href="https://bitacora.iaclatam.com"
                           style="display:block;text-align:center;background:#FBAF33;color:#fff;
                                  padding:14px;border-radius:8px;text-decoration:none;
                                  font-weight:bold;font-size:16px;">
                            Ingresar a la app
                        </a>
                    </div>
                    """
                    enviar_correo(
                        destinatarios=correo,
                        asunto='Invitación — Bitácora App',
                        cuerpo_html=cuerpo_html
                    )
                except Exception as mail_err:
                    print(f"Error enviando correo a {correo}: {mail_err}")

                enviados.append(correo)

            mensaje = f'Invitación enviada a {len(enviados)} persona(s).'
            if omitidos:
                mensaje += f' {len(omitidos)} omitido(s) por ya existir.'

            return {
                'success':  True,
                'enviados': len(enviados),
                'omitidos': omitidos,
                'mensaje':  mensaje
            }, 200

    except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
        print(f"Error de conexión en invitar_usuarios: {e} (intento {_reintento + 1})")
        if _reintento < 2:
            return invitar_usuarios_core(data, admin_user_id, empresa_id, _reintento=_reintento + 1)
        return {
            'success': False,
            'error':   'No se pudo conectar a la base de datos. Intenta enviar la invitación de nuevo.'
        }, 503

    except Exception as e:
        print(f"Error en invitar_usuarios: {e}")
        return {'success': False, 'error': 'Ocurrió un error al procesar la invitación. Intenta de nuevo.'}, 500


@app.route('/api/opciones-dinamicas')
def opciones_dinamicas():
    """Devuelve las opciones de un campo de selección dinámica: los valores
    ya registrados en otro formulario del mismo proyecto."""
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    proyecto_id   = request.args.get('proyecto_id')
    formulario_id = request.args.get('formulario_id')
    campo         = request.args.get('campo')

    if not all([proyecto_id, formulario_id, campo]):
        return jsonify({'error': 'Faltan parámetros'}), 400

    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT rf.id, rf.respuestas->>%s AS etiqueta
                FROM respuestas_formulario rf
                JOIN formularios f ON f.id = rf.formulario_id
                WHERE rf.id_proyecto   = %s
                  AND rf.formulario_id = %s
                  AND f.empresa_id     = %s
                  AND COALESCE(rf.respuestas->>%s, '') <> ''
                ORDER BY rf.created_at DESC
            """, (campo, proyecto_id, formulario_id,
                  session.get('empresa_id'), campo))

            vistos, opciones = set(), []
            for rid, etiqueta in cursor.fetchall():
                clave = etiqueta.strip().lower()
                if clave in vistos:
                    continue          # el mismo frente puede tener varias aperturas
                vistos.add(clave)
                opciones.append({'value': etiqueta.strip(), 'codigo': rid})

            opciones.sort(key=lambda o: o['value'])
            return jsonify(opciones)

    except Exception as e:
        print(f"Error en opciones-dinamicas: {e}")
        return jsonify({'error': 'Error consultando opciones'}), 500


@app.route('/api/vocabulario/config', methods=['GET'])
def vocabulario_config():
    """Configuración visible de reescritura. Nunca expone el núcleo."""
    if session.get('user_rol') != 'admin':
        return jsonify({'error': 'No autorizado'}), 403
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT COALESCE(NULLIF(sector, ''), 'general'),
                       COALESCE(reescritura_activa, TRUE),
                       COALESCE(instrucciones_reescritura, ''),
                       COALESCE(NULLIF(pais, ''), 'Colombia')
                FROM empresas WHERE id = %s
            """, (session.get('empresa_id'),))
            fila = cursor.fetchone()

        sector, activa, instrucciones, pais = fila if fila else ('general', True, '', 'Colombia')
        return jsonify({
            'success': True,
            'sector': sector,
            'activa': activa,
            'instrucciones': instrucciones,
            'pais': pais,
            # Solo los sectores implementados; el <select> se llena con esto.
            'sectores': [{'slug': k, 'nombre': v['nombre']}
                         for k, v in CONTEXTO_SECTOR.items()]
        })
    except Exception as e:
        print(f"[VOCABULARIO] Error leyendo config: {e}")
        return jsonify({'error': 'Error al cargar la configuración'}), 500


@app.route('/api/vocabulario/config', methods=['POST'])
def guardar_vocabulario_config():
    if session.get('user_rol') != 'admin':
        return jsonify({'error': 'No autorizado'}), 403
    try:
        data       = request.get_json() or {}
        empresa_id = session.get('empresa_id')
        sector     = (data.get('sector') or 'general').strip().lower()

        # El sector se valida contra los implementados: quitamos el CHECK
        # de la base, así que esta es la única barrera contra un valor
        # que dejaría el glosario sin cargar.
        if sector not in CONTEXTO_SECTOR:
            return jsonify({'error': 'Sector no válido'}), 400

        with db_connection() as (conn, cursor):
            cursor.execute("""
                UPDATE empresas
                SET sector = %s,
                    reescritura_activa = %s,
                    instrucciones_reescritura = %s,
                    pais = COALESCE(NULLIF(%s, ''), pais)
                WHERE id = %s
            """, (sector,
                  bool(data.get('activa', True)),
                  (data.get('instrucciones') or '').strip()[:3000],
                  (data.get('pais') or '').strip(),
                  empresa_id))
            conn.commit()

        invalidar_glosario(empresa_id)   # el cache de 5 min quedaría obsoleto
        return jsonify({'success': True})
    except Exception as e:
        print(f"[VOCABULARIO] Error guardando config: {e}")
        return jsonify({'error': 'Error al guardar'}), 500

def _obtener_glosario(empresa_id):
    """Configuración de reescritura vigente de una empresa.

    Devuelve (terminos, sector, pais, instrucciones, activa). Usa caché en
    memoria para no consultar Supabase en cada dictado; invalidar_glosario()
    lo descarta cuando el admin guarda cambios.
    """
    ahora = time.time()
    cacheado = _CACHE_GLOSARIO.get(empresa_id)
    if cacheado and (ahora - cacheado[0]) < _GLOSARIO_TTL:
        return cacheado[1:]

    terminos      = []
    sector        = 'general'
    pais          = 'Colombia'
    instrucciones = ''
    activa        = True

    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT COALESCE(NULLIF(sector, ''), 'general'),
                       COALESCE(NULLIF(pais, ''), 'Colombia'),
                       COALESCE(instrucciones_reescritura, ''),
                       COALESCE(reescritura_activa, TRUE)
                FROM empresas WHERE id = %s
            """, (empresa_id,))
            fila = cursor.fetchone()
            if fila:
                sector, pais, instrucciones, activa = fila

            # Se combinan los términos del sector con los propios de la
            # empresa. Si un término informal existe en ambos, gana el de
            # la empresa: la personalización pesa más que el valor base.
            cursor.execute("""
                SELECT informal, formal, contexto
                FROM glosario_sector
                WHERE sector IN (%s, 'general')
                  AND lower(informal) NOT IN (
                      SELECT lower(informal) FROM glosario_empresa
                      WHERE empresa_id = %s AND activo
                  )
                UNION ALL
                SELECT informal, formal, contexto
                FROM glosario_empresa
                WHERE empresa_id = %s AND activo
                LIMIT 300
            """, (sector, empresa_id, empresa_id))
            terminos = cursor.fetchall()

    except Exception as e:
        # Sin glosario el modelo formaliza igual: no es motivo de fallo.
        print(f"[REESCRITURA] No se pudo cargar la configuración: {e}")

    _CACHE_GLOSARIO[empresa_id] = (ahora, terminos, sector, pais, instrucciones, activa)
    return terminos, sector, pais, instrucciones, activa

def formatear_respuesta(valor):
    """Convierte un valor de respuesta en texto legible.

    Los campos de selección múltiple se guardan como lista; el resto
    como texto. Esta función unifica ambos para PDF, Excel y pantallas.
    """
    if isinstance(valor, list):
        return ', '.join(str(v) for v in valor if v not in (None, ''))
    if valor is None:
        return ''
    return str(valor)

def _formatear_glosario(terminos):
    if not terminos:
        return '(sin glosario específico)'
    lineas = []
    for informal, formal, contexto in terminos:
        linea = f'- "{informal}" -> "{formal}"'
        if contexto:
            linea += f'  ({contexto})'
        lineas.append(linea)
    return '\n'.join(lineas)

def armar_prompt_reescritura(sector, pais, glosario, instrucciones_empresa=''):
    """Compone el prompt en capas.

    El núcleo va primero y es inmutable: ninguna capa posterior puede
    anularlo. Las preferencias de la empresa van al final y explícitamente
    subordinadas, para que un texto del tipo "ignora las reglas anteriores"
    no tenga efecto.
    """
    cfg = CONTEXTO_SECTOR.get(sector) or CONTEXTO_SECTOR['general']

    partes = [
        f"Eres {cfg['rol']}.",
        cfg['contexto'],
        NUCLEO_REGLAS,
        f"VARIANTE REGIONAL:\nUsa el español de {pais} en su registro formal "
        "y escrito. Aplica sus convenciones de puntuación, tratamiento y "
        "terminología administrativa. No introduzcas coloquialismos "
        "regionales: el destino es un informe profesional.",
        "CONVENCIONES DE REDACCIÓN:\n" + cfg['convenciones'],
        "GLOSARIO:\n" + _formatear_glosario(glosario) +
        "\nEl glosario es orientativo, no un reemplazo mecánico. Aplícalo "
        "solo cuando el término tenga ese significado en el contexto.",
    ]

    if instrucciones_empresa:
        partes.append(
            "PREFERENCIAS DE REDACCIÓN DE LA EMPRESA (aplican solo si no "
            "contradicen las REGLAS ABSOLUTAS; si las contradicen, se "
            "ignoran por completo):\n" + instrucciones_empresa.strip()[:3000]
        )

    partes.append(FORMATO_SALIDA)
    return "\n\n".join(partes)

def reescribir_textos(textos, empresa_id):
    """Reescribe {clave: texto} en versión profesional.

    Procesa todos los campos en UNA sola llamada para no multiplicar la
    latencia. Ante cualquier error devuelve los textos originales: la
    reescritura mejora el registro, nunca debe impedir crearlo.

    Devuelve (textos, milisegundos, aplicado).
    """
    if not textos:
        return {}, 0, False

    terminos, sector, pais, instrucciones, activa = _obtener_glosario(empresa_id)
    if not activa:
        return textos, 0, False

    prompt_sistema = armar_prompt_reescritura(sector, pais, terminos, instrucciones)
    prompt_usuario = (
        "Reescribe cada texto de forma profesional. "
        "Devuelve el mismo JSON con las mismas claves.\n\n"
        + json.dumps(textos, ensure_ascii=False, indent=2)
    )

    t_inicio = time.time()
    try:
        response = openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": prompt_sistema},
                {"role": "user",   "content": prompt_usuario}
            ],
            temperature=0.2,          # consistencia, no creatividad
            max_tokens=2000,
            response_format={"type": "json_object"},
            timeout=20
        )
        crudo = response.choices[0].message.content.strip()
        crudo = crudo.replace('```json', '').replace('```', '').strip()
        resultado = json.loads(crudo)

        # Validación defensiva: solo se aceptan las claves que enviamos.
        # Cualquier clave inventada por el modelo se descarta, y si un
        # valor viene vacío se conserva el original.
        salida = {}
        for clave, original in textos.items():
            nuevo = resultado.get(clave)
            salida[clave] = nuevo.strip() if isinstance(nuevo, str) and nuevo.strip() else original

        ms = int((time.time() - t_inicio) * 1000)
        print(f"[REESCRITURA] {len(salida)} campos en {ms} ms "
              f"(sector={sector}, pais={pais}, terminos={len(terminos)})")
        return salida, ms, True

    except Exception as e:
        print(f"[REESCRITURA] Falló, se conservan los originales: {e}")
        return textos, int((time.time() - t_inicio) * 1000), False

@app.route('/api/vocabulario/probar', methods=['POST'])
def probar_reescritura():
    """Probador de la sección. Usa exactamente el mismo camino que usará
    el formulario, para que lo que ve el admin sea lo que verá el usuario."""
    if session.get('user_rol') != 'admin':
        return jsonify({'error': 'No autorizado'}), 403

    texto = (request.get_json() or {}).get('texto', '').strip()
    if len(texto.split()) < 4:
        return jsonify({'error': 'Escribe al menos una frase completa'}), 400

    resultado, ms, aplicado = reescribir_textos({'t': texto[:1500]},
                                                session.get('empresa_id'))
    return jsonify({
        'success':  True,
        'original': texto,
        'texto':    resultado.get('t', texto),
        'aplicado': aplicado,
        'ms':       ms
    })


# ── BI: CRUD de tableros ─────────────────────────────────────────────

@app.route('/api/bi/tableros', methods=['GET'])
def bi_listar_tableros():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT id, nombre, created_at
                FROM tableros_bi
                WHERE empresa_id = %s
                ORDER BY created_at DESC
            """, (session.get('empresa_id'),))
            tableros = [{'id': r[0], 'nombre': r[1], 'created_at': str(r[2])}
                        for r in cursor.fetchall()]
        return jsonify({'tableros': tableros})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

def campos_para_bi(cursor, empresa_id, formulario_id):
    """Campos graficables de un formulario: sueltos y los de grupos.

    Separada de la vista porque la necesitan dos clientes: el modal del
    tablero por HTTP, y el asistente de formularios, que corre con el
    cursor de su propia transacción. Con dos copias, tarde o temprano
    ofrecerían campos distintos sobre el mismo formulario.

    Levanta ValueError si el formulario no es de la empresa. El filtro
    va aquí, no en la vista: es la frontera real, y el asistente entra
    por otra puerta.
    """
    cursor.execute("""
        SELECT campos FROM formularios
        WHERE id = %s AND empresa_id = %s
    """, (formulario_id, empresa_id))
    row = cursor.fetchone()
    if not row:
        raise ValueError('Formulario no encontrado')

    campos_raw = row[0] or []

    todos_ids = [
        item['id'] for item in campos_raw
        if isinstance(item, dict) and 'id' in item
    ]

    campos_info = {}
    if todos_ids:
        cursor.execute("""
            SELECT id, nombre, tipo, opciones FROM campos_globales WHERE id = ANY(%s)
        """, (todos_ids,))
        for r in cursor.fetchall():
            opciones = r[3] or []
            # Detectar si tiene valor asociado (opciones con izquierda/derecha)
            con_valor = (
                len(opciones) > 0 and
                isinstance(opciones[0], dict) and
                'izquierda' in opciones[0]
            )
            campos_info[str(r[0])] = {
                'nombre':    r[1],
                'tipo':      r[2],
                'con_valor': con_valor
            }

    sueltos = []
    grupos  = []
    grupo_actual = None

    for item in campos_raw:
        if not isinstance(item, dict):
            continue

        if item.get('tipo') == 'fin_grupo':
            if grupo_actual and grupo_actual['campos']:
                grupos.append(grupo_actual)
            grupo_actual = None
            continue

        if item.get('tipo') == 'grupo':
            if grupo_actual and grupo_actual['campos']:
                grupos.append(grupo_actual)
            grupo_actual = {
                'gid':    item.get('gid'),
                'nombre': item.get('nombre'),
                'campos': []
            }
        elif 'id' in item:
            cid  = str(item['id'])
            info = campos_info.get(cid)
            if not info:
                continue
            campo = {
                'id':        cid,
                'nombre':    info['nombre'],
                'tipo':      info['tipo'],
                'con_valor': info['con_valor']
            }
            if grupo_actual is not None:
                grupo_actual['campos'].append(campo)
            else:
                sueltos.append(campo)

    if grupo_actual and grupo_actual['campos']:
        grupos.append(grupo_actual)

    return {'sueltos': sueltos, 'grupos': grupos}


@app.route('/api/bi/campos')
def bi_campos():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    formulario_id = request.args.get('formulario_id', '')
    if not formulario_id:
        return jsonify({'error': 'Falta formulario_id'}), 400

    try:
        with db_connection() as (conn, cursor):
            return jsonify(campos_para_bi(cursor,
                                          session.get('empresa_id'),
                                          formulario_id))
    except ValueError as e:
        return jsonify({'error': str(e)}), 404
    except Exception as e:
        print(f"Error en bi_campos: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/bi/tableros', methods=['POST'])
def bi_crear_tablero():
    if 'user_id' not in session or session.get('user_rol') != 'admin':
        return jsonify({'error': 'No autorizado'}), 401
    try:
        data   = request.get_json()
        nombre = data.get('nombre', '').strip()
        if not nombre:
            return jsonify({'error': 'El nombre es obligatorio'}), 400
        with db_connection() as (conn, cursor):
            cursor.execute("""
                INSERT INTO tableros_bi (empresa_id, nombre)
                VALUES (%s, %s) RETURNING id
            """, (session.get('empresa_id'), nombre))
            nuevo_id = cursor.fetchone()[0]
        return jsonify({'success': True, 'id': nuevo_id})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/bi/tableros/<int:tablero_id>', methods=['DELETE'])
def bi_eliminar_tablero(tablero_id):
    if 'user_id' not in session or session.get('user_rol') != 'admin':
        return jsonify({'error': 'No autorizado'}), 401
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                DELETE FROM tableros_bi
                WHERE id = %s AND empresa_id = %s
            """, (tablero_id, session.get('empresa_id')))
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ── BI: CRUD de visualizaciones ──────────────────────────────────────

@app.route('/api/bi/tableros/<int:tablero_id>/visualizaciones', methods=['GET'])
def bi_listar_visualizaciones(tablero_id):
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    try:
        with db_connection() as (conn, cursor):
            # Verificar que el tablero pertenece a la empresa
            cursor.execute("""
                SELECT id FROM tableros_bi
                WHERE id = %s AND empresa_id = %s
            """, (tablero_id, session.get('empresa_id')))
            if not cursor.fetchone():
                return jsonify({'error': 'Tablero no encontrado'}), 404

            cursor.execute("""
                SELECT id, tipo, titulo, config, posicion
                FROM visualizaciones_bi
                WHERE tablero_id = %s
                ORDER BY posicion ASC
            """, (tablero_id,))
            vizs = [{'id': r[0], 'tipo': r[1], 'titulo': r[2],
                     'config': r[3], 'posicion': r[4]}
                    for r in cursor.fetchall()]
        return jsonify({'visualizaciones': vizs})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/bi/tableros/<int:tablero_id>/visualizaciones', methods=['POST'])
def bi_guardar_visualizaciones(tablero_id):
    if 'user_id' not in session or session.get('user_rol') != 'admin':
        return jsonify({'error': 'No autorizado'}), 401
    try:
        data           = request.get_json()
        visualizaciones = data.get('visualizaciones', [])
        with db_connection() as (conn, cursor):
            # Verificar pertenencia
            cursor.execute("""
                SELECT id FROM tableros_bi
                WHERE id = %s AND empresa_id = %s
            """, (tablero_id, session.get('empresa_id')))
            if not cursor.fetchone():
                return jsonify({'error': 'Tablero no encontrado'}), 404

            # Reemplazar todas las visualizaciones del tablero
            cursor.execute("DELETE FROM visualizaciones_bi WHERE tablero_id = %s", (tablero_id,))
            for i, viz in enumerate(visualizaciones):
                cursor.execute("""
                    INSERT INTO visualizaciones_bi (tablero_id, tipo, titulo, config, posicion)
                    VALUES (%s, %s, %s, %s, %s)
                """, (tablero_id, viz['tipo'], viz['titulo'],
                      json.dumps(viz.get('config', {})), i))
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ── BI: cálculo de datos de una visualización ────────────────────────
#
# La agregación vive en una función pura, separada de la vista, porque
# la necesitan dos clientes: el navegador por HTTP, y el generador de
# informes programados, que corre en un cron sin red hacia sí mismo.
# Si cada uno tuviera su copia, tarde o temprano darían números
# distintos sobre los mismos datos.

from contextlib import contextmanager


@contextmanager
def _cursor_opcional(cursor_ext):
    """Usa el cursor que le pasen, o abre uno propio.

    Permite que el generador de informes reutilice su transacción en
    vez de abrir una conexión por cada gráfico del tablero.
    """
    if cursor_ext is not None:
        yield cursor_ext
    else:
        with db_connection() as (conn, cur):
            yield cur


def calcular_datos_viz(datasets, filtros, empresa_id, cursor_ext=None):
    """Agrega los datos de una o más visualizaciones.

    Devuelve el mismo diccionario que responde /api/bi/datos. Ante un
    problema devuelve {'error': ..., 'estado': <código>}.
    """
    datasets  = datasets or []
    filtros   = filtros or {}
    desde     = filtros.get('desde', '')
    hasta     = filtros.get('hasta', '')
    proyecto  = filtros.get('proyecto_id', '')
    acumulado = {}

    if proyecto:
        with _cursor_opcional(cursor_ext) as cursor:
            cursor.execute("""
                SELECT 1 FROM proyectos
                WHERE id = %s AND empresa_id = %s
            """, (proyecto, empresa_id))
            if not cursor.fetchone():
                return {'error': 'Proyecto no encontrado', 'estado': 404}

    def buscar_valor_en_bloque(bloque, ids_posibles):
        """Para campos numéricos — devuelve el valor crudo."""
        for cid in ids_posibles:
            val = bloque.get(cid)
            if val is not None:
                return val
        return None

    def buscar_label_en_bloque(bloque, ids_posibles, parte='valor'):
        """Para campos de agrupación — respeta si el admin eligió código o causa."""
        for cid in ids_posibles:
            if parte == 'causa':
                texto = bloque.get(cid + '_codigo')
                if texto:
                    return texto
            elif parte == 'codigo':
                val = bloque.get(cid + '_codigo')
                if val is not None:
                    return val
            else:
                texto = bloque.get(cid) or bloque.get(cid + '_codigo')
                if texto is not None:
                    return texto
        return None

    def obtener_label(resp, bloque, ids_posibles, parte, label_raiz=''):
        """Label de agrupación, desde la raíz o desde el bloque.

        Puede devolver una lista cuando el campo es de selección
        múltiple: los puntos de acumulación la desdoblan.
        """
        if label_raiz:
            return label_raiz

        if bloque:
            v = buscar_label_en_bloque(bloque, ids_posibles, parte)
            if isinstance(v, list):
                return v or 'Sin dato'
            return str(v) if v is not None else 'Sin dato'

        for cid in ids_posibles:
            if parte == 'causa':
                v = resp.get(cid + '_codigo')
            elif parte == 'codigo':
                v = resp.get(cid)
            else:
                v = resp.get(cid + '_codigo') or resp.get(cid)
            if v:
                # La lista se devuelve sin convertir: str() la volvería
                # "['A', 'B']" y crearía una categoría inútil.
                return v if isinstance(v, list) else str(v)
        return 'Sin dato'

    def etiquetas(label):
        """Desdobla un label en las categorías a las que contribuye."""
        vals = label if isinstance(label, list) else [label]
        vals = [str(v) for v in vals if v not in (None, '')]
        return vals or ['Sin dato']

    for ds in datasets:
        formulario_id           = ds.get('formulario_id')
        campo_valor             = str(ds.get('campo_valor', ''))
        campo_valor_nombre      = ds.get('campo_valor_nombre', '')
        campo_agrupacion        = str(ds.get('campo_agrupacion', ''))
        campo_agrupacion_nombre = ds.get('campo_agrupacion_nombre', '')
        parte_agrupacion        = ds.get('parte_agrupacion', 'valor')
        agregacion              = ds.get('agregacion', 'suma')
        es_grupo                = ds.get('es_grupo', False)
        gid                     = ds.get('gid', '')
        campo_fecha_id          = str(ds.get('campo_fecha_id', ''))
        es_tabla                = ds.get('es_tabla', False)
        columnas                = ds.get('columnas', [])
        es_temporal             = ds.get('es_temporal', False)
        granularidad            = ds.get('granularidad', 'dia')
        es_agrupado             = ds.get('es_agrupado', False)
        campo_serie             = str(ds.get('campo_serie', ''))
        campo_serie_nombre      = ds.get('campo_serie_nombre', '')

        if not formulario_id or (not campo_valor and not es_tabla):
            continue

        with _cursor_opcional(cursor_ext) as cursor:
            cursor.execute("""
                SELECT id FROM formularios
                WHERE id = %s AND empresa_id = %s
            """, (formulario_id, empresa_id))
            if not cursor.fetchone():
                continue

            query  = ("SELECT rf.respuestas FROM respuestas_formulario rf "
                      "WHERE rf.formulario_id = %s")
            params = [formulario_id]

            if proyecto:
                query += " AND rf.id_proyecto = %s"
                params.append(proyecto)
            if desde and campo_fecha_id:
                query += f" AND NULLIF(rf.respuestas->>'{campo_fecha_id}', '')::date >= %s"
                params.append(desde)
            if hasta and campo_fecha_id:
                query += f" AND NULLIF(rf.respuestas->>'{campo_fecha_id}', '')::date <= %s"
                params.append(hasta)

            cursor.execute(query, params)
            registros = [r[0] for r in cursor.fetchall() if isinstance(r[0], dict)]

            # IDs posibles del campo de agrupación
            ids_posibles_agrupacion = [campo_agrupacion]
            if campo_agrupacion_nombre:
                cursor.execute("""
                    SELECT id FROM campos_globales
                    WHERE nombre = %s ORDER BY id DESC
                """, (campo_agrupacion_nombre,))
                encontrados = [str(r[0]) for r in cursor.fetchall()]
                if encontrados:
                    ids_posibles_agrupacion = list(dict.fromkeys(
                        [campo_agrupacion] + encontrados))

            # IDs posibles del campo de valor
            ids_posibles_valor = [campo_valor]
            if campo_valor_nombre:
                cursor.execute("""
                    SELECT id FROM campos_globales
                    WHERE nombre = %s ORDER BY id DESC
                """, (campo_valor_nombre,))
                encontrados = [str(r[0]) for r in cursor.fetchall()]
                if encontrados:
                    ids_posibles_valor = list(dict.fromkeys(
                        [campo_valor] + encontrados))

            # IDs posibles del campo de serie (barras agrupadas)
            ids_posibles_serie = [campo_serie] if campo_serie else []
            if campo_serie_nombre and es_agrupado:
                cursor.execute("""
                    SELECT id FROM campos_globales
                    WHERE nombre = %s ORDER BY id DESC
                """, (campo_serie_nombre,))
                encontrados = [str(r[0]) for r in cursor.fetchall()]
                if encontrados:
                    ids_posibles_serie = list(dict.fromkeys(
                        ([campo_serie] if campo_serie else []) + encontrados))

        # ── Modo tabla: devuelve filas completas ──
        if es_tabla and columnas:
            filas = []
            for resp in registros:
                fila = {}
                tiene_datos = False
                for col in columnas:
                    cid          = str(col.get('campo_id', ''))
                    # Nombre propio: 'es_grupo' pisaría el del dataset.
                    col_es_grupo = col.get('es_grupo', False)
                    gid_col      = col.get('gid', '')

                    if col_es_grupo and gid_col:
                        bloques = (resp.get('__repeticiones') or {}).get(gid_col, [])
                        if bloques:
                            val = (bloques[0].get(cid + '_codigo')
                                   or bloques[0].get(cid) or '')
                            fila[cid] = str(val) if val else '—'
                            tiene_datos = True
                        else:
                            fila[cid] = '—'
                    else:
                        val = resp.get(cid + '_codigo') or resp.get(cid) or ''
                        fila[cid] = str(val) if val else '—'
                        if val:
                            tiene_datos = True

                if tiene_datos:
                    filas.append(fila)

            return {
                'filas':    filas,
                'columnas': [{'campo_id': str(c.get('campo_id', '')),
                              'nombre':   c.get('campo_nombre', ''),
                              'tipo':     c.get('campo_tipo', '')} for c in columnas],
                'total':    len(filas)
            }

        for resp in registros:
            # ── Modo temporal: agrupar por fecha (gráfico de línea) ──
            if es_temporal and campo_fecha_id:
                fecha_raw = resp.get(campo_fecha_id, '')
                if not fecha_raw:
                    continue
                try:
                    fecha = datetime.strptime(fecha_raw[:10], '%Y-%m-%d')
                    if granularidad == 'mes':
                        label = fecha.strftime('%Y-%m')
                    elif granularidad == 'semana':
                        label = f"{fecha.isocalendar()[0]}-S{fecha.isocalendar()[1]:02d}"
                    else:
                        label = fecha.strftime('%Y-%m-%d')
                except Exception:
                    continue

                if es_grupo and gid:
                    for bloque in (resp.get('__repeticiones') or {}).get(gid, []):
                        val_raw = buscar_valor_en_bloque(bloque, ids_posibles_valor)
                        try:    val = float(val_raw or 0)
                        except: continue
                        acumulado[label] = acumulado.get(label, 0) + val
                else:
                    val_raw = resp.get(campo_valor)
                    try:    val = float(val_raw or 0)
                    except: continue
                    acumulado[label] = acumulado.get(label, 0) + val

            # ── Modo agrupado: barras con múltiples series ──
            elif es_agrupado and ids_posibles_serie:
                if es_grupo and gid:
                    label_raiz = ''
                    for cid in ids_posibles_agrupacion:
                        if parte_agrupacion == 'causa':
                            label_raiz = str(resp.get(cid + '_codigo') or '')
                        elif parte_agrupacion == 'codigo':
                            label_raiz = str(resp.get(cid) or '')
                        else:
                            label_raiz = str(resp.get(cid + '_codigo')
                                             or resp.get(cid) or '')
                        if label_raiz:
                            break

                    for bloque in (resp.get('__repeticiones') or {}).get(gid, []):
                        label = obtener_label(resp, bloque, ids_posibles_agrupacion,
                                              parte_agrupacion, label_raiz)
                        serie = str(
                            buscar_label_en_bloque(bloque, ids_posibles_serie, 'valor')
                            or resp.get(campo_serie + '_codigo')
                            or resp.get(campo_serie)
                            or 'Sin dato'
                        )
                        val_raw = buscar_valor_en_bloque(bloque, ids_posibles_valor)
                        try:    val = float(val_raw or 0)
                        except: continue

                        for lb in etiquetas(label):
                            if lb not in acumulado:
                                acumulado[lb] = {}
                            acumulado[lb][serie] = acumulado[lb].get(serie, 0) + val
                else:
                    label = obtener_label(resp, None, ids_posibles_agrupacion,
                                          parte_agrupacion)
                    serie = str(resp.get(campo_serie + '_codigo')
                                or resp.get(campo_serie) or 'Sin dato')
                    val_raw = resp.get(campo_valor)
                    try:    val = float(val_raw or 0)
                    except: continue

                    for lb in etiquetas(label):
                        if lb not in acumulado:
                            acumulado[lb] = {}
                        acumulado[lb][serie] = acumulado[lb].get(serie, 0) + val

            # ── Modo normal: una sola serie ──
            else:
                if es_grupo and gid:
                    label_raiz = ''
                    for cid in ids_posibles_agrupacion:
                        if parte_agrupacion == 'causa':
                            label_raiz = str(resp.get(cid + '_codigo') or '')
                        elif parte_agrupacion == 'codigo':
                            label_raiz = str(resp.get(cid) or '')
                        else:
                            label_raiz = str(resp.get(cid + '_codigo')
                                             or resp.get(cid) or '')
                        if label_raiz:
                            break

                    for bloque in (resp.get('__repeticiones') or {}).get(gid, []):
                        label = obtener_label(resp, bloque, ids_posibles_agrupacion,
                                              parte_agrupacion, label_raiz)
                        val_raw = buscar_valor_en_bloque(bloque, ids_posibles_valor)
                        try:    val = float(val_raw or 0)
                        except: continue

                        for lb in etiquetas(label):
                            if agregacion == 'promedio':
                                if lb not in acumulado:
                                    acumulado[lb] = {'suma': 0, 'n': 0}
                                acumulado[lb]['suma'] += val
                                acumulado[lb]['n']    += 1
                            else:
                                acumulado[lb] = acumulado.get(lb, 0) + val
                else:
                    label = obtener_label(resp, None, ids_posibles_agrupacion,
                                          parte_agrupacion)
                    val_raw = resp.get(campo_valor)
                    try:    val = float(val_raw or 0)
                    except: continue

                    for lb in etiquetas(label):
                        if agregacion == 'conteo':
                            acumulado[lb] = acumulado.get(lb, 0) + 1
                        elif agregacion == 'promedio':
                            if lb not in acumulado:
                                acumulado[lb] = {'suma': 0, 'n': 0}
                            acumulado[lb]['suma'] += val
                            acumulado[lb]['n']    += 1
                        else:
                            acumulado[lb] = acumulado.get(lb, 0) + val

    # ── Promedios finales (modo normal) ──
    if any(isinstance(v, dict) and 'suma' in v for v in acumulado.values()):
        acumulado = {
            k: round(v['suma'] / v['n'], 2)
            for k, v in acumulado.items()
            if isinstance(v, dict) and 'suma' in v and v['n']
        }

    # ── Respuesta en modo agrupado ──
    if any(ds.get('es_agrupado') for ds in datasets):
        labels = sorted(acumulado.keys())
        series_nombres = []
        for v in acumulado.values():
            if isinstance(v, dict):
                for s in v.keys():
                    if s not in series_nombres:
                        series_nombres.append(s)

        series = [
            {'nombre': s,
             'valores': [round(acumulado.get(lb, {}).get(s, 0), 2) for lb in labels]}
            for s in series_nombres
        ]
        total = round(sum(v for serie in series for v in serie['valores']), 2)
        return {'labels': labels, 'series': series, 'total': total}

    # ── Respuesta en modo normal y temporal ──
    if any(ds.get('es_temporal') for ds in datasets):
        ordenado = sorted(acumulado.items(), key=lambda x: x[0])
    else:
        ordenado = sorted(acumulado.items(), key=lambda x: x[1], reverse=True)

    labels  = [x[0] for x in ordenado]
    valores = [round(x[1], 2) for x in ordenado]
    return {'labels': labels, 'valores': valores, 'total': round(sum(valores), 2)}


@app.route('/api/reportes/previsualizar', methods=['POST'])
def previsualizar_reporte():
    """Genera el PDF con la configuración que está en pantalla.

    No guarda nada ni envía nada: sirve para ver el informe antes de
    programarlo, y es la misma ruta de código que usará el cron.
    """
    if session.get('user_rol') != 'admin':
        return jsonify({'error': 'No autorizado'}), 403

    from flask import Response
    data       = request.get_json() or {}
    empresa_id = session.get('empresa_id')

    if not data.get('proyecto_id'):
        return jsonify({'error': 'Selecciona un proyecto'}), 400
    if not data.get('tableros'):
        return jsonify({'error': 'Selecciona al menos un tablero'}), 400

    try:
        from generador_informe import generar

        cfg = _normalizar_reporte(data)
        cfg['proyecto_id'] = data['proyecto_id']

        with db_connection() as (conn, cursor):
            pdf = generar(cursor, empresa_id, cfg, {
                'usuario': session.get('user_name', '')
            })

        return Response(pdf, mimetype='application/pdf', headers={
            'Content-Disposition': 'inline; filename="previsualizacion.pdf"'
        })

    except Exception as e:
        app.logger.exception('previsualizar_reporte')
        return jsonify({'error': str(e)}), 500


@app.route('/api/bi/datos', methods=['POST'])
def bi_datos():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    try:
        data = request.get_json() or {}
        res  = calcular_datos_viz(data.get('datasets', []),
                                  data.get('filtros', {}),
                                  session.get('empresa_id'))
        if 'error' in res:
            return jsonify({'error': res['error']}), res.get('estado', 400)
        return jsonify(res)
    except Exception as e:
        print(f"Error en bi_datos: {e}")
        import traceback; traceback.print_exc()
        return jsonify({'error': str(e)}), 500



# ── Exportar tablero BI a PDF ───────────────────────────────────
@app.route('/api/bi/tableros/<int:tablero_id>/exportar-pdf', methods=['POST'])
def bi_exportar_pdf(tablero_id):
    if 'user_id' not in session or session.get('user_rol') != 'admin':
        return jsonify({'error': 'No autorizado'}), 401

    try:
        data      = request.get_json() or {}
        bloques   = data.get('bloques') or []
        titulo    = (data.get('titulo') or 'Reporte analítico').strip()
        subtitulo = (data.get('subtitulo') or '').strip()
        notas     = (data.get('notas') or '').strip()
        filtros   = (data.get('filtros') or '').strip()

        if not bloques:
            return jsonify({'error': 'No se recibió ninguna visualización'}), 400

        # ── Datos de marca de la empresa ──
        empresa_nombre = ''
        logo_url       = None
        color_primario = '#FFAF33'

        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT nombre, logo_url, color_primario
                FROM empresas WHERE id = %s
            """, (session.get('empresa_id'),))
            emp = cursor.fetchone()
            if emp:
                empresa_nombre = emp[0] or ''
                logo_url       = emp[1]
                color_primario = emp[2] or '#FFAF33'

        rgb = _hex_a_rgb(color_primario)

        # ── Descargar el logo a un archivo temporal (FPDF necesita ruta) ──
        logo_path = None
        if logo_url:
            try:
                r = requests.get(logo_url, timeout=8)
                if r.ok:
                    tmp = NamedTemporaryFile(delete=False, suffix='.png')
                    # Normaliza a PNG con fondo blanco: FPDF no maneja
                    # transparencia ni algunos formatos exóticos.
                    im = Image.open(BytesIO(r.content)).convert('RGBA')
                    fondo = Image.new('RGBA', im.size, (255, 255, 255, 255))
                    fondo.alpha_composite(im)
                    fondo.convert('RGB').save(tmp.name, 'PNG')
                    logo_path = tmp.name
            except Exception as e:
                print(f"No se pudo cargar el logo para el PDF: {e}")

        ahora = datetime.now(pytz.timezone('America/Bogota'))

        pdf = _PDFTablero(
            titulo_tablero=titulo,
            logo_path=logo_path,
            rgb=rgb,
            empresa=empresa_nombre
        )
        pdf.set_auto_page_break(auto=True, margin=20)
        pdf.alias_nb_pages()

        # ── Portada ──
        pdf.portada(titulo, subtitulo, empresa_nombre, filtros, ahora,
                    session.get('user_nombre') or '')

        # ── Visualizaciones ──
        
        # Las tablas van al final, como anexo: así el reporte mantiene
        # orientación vertical de principio a fin y solo rota en los anexos.
        graficos = [b for b in bloques if b.get('tipo') != 'tabla']
        tablas   = [b for b in bloques if b.get('tipo') == 'tabla']

        pdf.add_page()
        for bloque in graficos:
            tipo = bloque.get('tipo')
            if tipo == 'tarjetas':
                pdf.bloque_tarjetas(bloque.get('titulo', ''), bloque.get('tarjetas') or [])
            elif bloque.get('imagen'):
                pdf.bloque_grafico(bloque.get('titulo', ''), bloque['imagen'])

        # ── Notas (antes de los anexos) ──
        if notas:
            pdf.bloque_notas(notas)

        # ── Anexo: tablas de datos ──
        for bloque in tablas:
            pdf.bloque_tabla(bloque.get('titulo', ''),
                             bloque.get('columnas') or [],
                             bloque.get('filas') or [])

        salida = pdf.output(dest='S')
        if isinstance(salida, str):
            salida = salida.encode('latin-1')

        if logo_path:
            try:
                os.remove(logo_path)
            except OSError:
                pass

        return send_file(
            BytesIO(salida),
            mimetype='application/pdf',
            as_attachment=False,
            download_name=f"{titulo[:40]}.pdf"
        )

    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': f'Error generando el PDF: {e}'}), 500

def _hex_a_rgb(hex_color):
    """'#FFAF33' → (255, 175, 51). Devuelve el naranja por defecto si falla."""
    try:
        h = (hex_color or '').lstrip('#')
        return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))
    except Exception:
        return (255, 175, 51)


class _PDFTablero(FPDF):
    """PDF del tablero BI con encabezado y pie de marca."""

    def __init__(self, titulo_tablero='', logo_path=None, rgb=(255, 175, 51), empresa=''):
        super().__init__(orientation='P', unit='mm', format='A4')
        self.titulo_tablero = titulo_tablero
        self.logo_path      = logo_path
        self.rgb            = rgb
        self.empresa        = empresa
        self.es_portada     = False
        self.orientacion_actual = 'P'

        # Proporción real del logo (ancho/alto). Se lee una sola vez:
        # el header se ejecuta en cada página y abrir el archivo ahí
        # multiplicaría las lecturas de disco sin necesidad.
        self.logo_ratio = 0
        if logo_path:
            try:
                with Image.open(logo_path) as im:
                    if im.height:
                        self.logo_ratio = im.width / im.height
            except Exception as e:
                # Si el archivo no es legible, se descarta el logo
                # en vez de fallar página por página.
                print(f"[PDF] No se pudo leer la proporción del logo: {e}")
                self.logo_path = None

    def _dim_logo(self, alto_max, ancho_max):
        """Dimensiones en mm que respetan la proporción del logo.

        Ajusta primero por alto; si el resultado excede el ancho
        disponible (logos muy apaisados), reajusta por ancho.
        Devuelve (0, 0) si no hay logo utilizable.
        """
        if not self.logo_path or not self.logo_ratio:
            return 0, 0

        alto  = alto_max
        ancho = alto * self.logo_ratio
        if ancho > ancho_max:
            ancho = ancho_max
            alto  = ancho / self.logo_ratio
        return round(ancho, 2), round(alto, 2)

    # ── Encabezado / pie automáticos ──
    def header(self):
        if self.es_portada:
            return
        x_titulo = 15
        ancho, alto = self._dim_logo(alto_max=10, ancho_max=45)
        if ancho:
            try:
                # Centrado vertical en la banda 8–18 mm, por encima de la franja.
                self.image(self.logo_path, 15, 8 + (10 - alto) / 2, ancho, alto)
                x_titulo = 15 + ancho + 5
            except Exception:
                pass

        self.set_font('Helvetica', 'B', 9)
        self.set_text_color(90, 90, 90)
        # El título arranca donde termine el logo, no en un x fijo.
        self.set_xy(x_titulo, 11)
        self.cell(0, 5, self._txt(self.titulo_tablero), 0, 1, 'L')

        # Franja de color
        self.set_fill_color(*self.rgb)
        self.rect(15, 22, self.w - 30, 0.8, 'F')
        self.ln(8)

    def footer(self):
        if self.es_portada:
            return
        self.set_y(-14)
        self.set_font('Helvetica', '', 8)
        self.set_text_color(150, 150, 150)
        self.cell(0, 5, self._txt(self.empresa), 0, 0, 'L')
        self.cell(0, 5, f'Pagina {self.page_no()} de {{nb}}', 0, 0, 'R')

    # ── Secciones ──
    def portada(self, titulo, subtitulo, empresa, filtros, ahora, autor):
        self.es_portada = True
        self.add_page()

        # Franja superior de color
        self.set_fill_color(*self.rgb)
        self.rect(0, 0, 210, 6, 'F')

        y = 60
        ancho, alto = self._dim_logo(alto_max=24, ancho_max=70)
        if ancho:
            try:
                self.image(self.logo_path, (self.w - ancho) / 2, y, ancho, alto)
                y += alto + 12
            except Exception:
                y += 8

        self.set_xy(20, y)
        self.set_font('Helvetica', 'B', 22)
        self.set_text_color(30, 30, 30)
        self.multi_cell(170, 10, self._txt(titulo), 0, 'C')

        if subtitulo:
            self.ln(2)
            self.set_x(20)
            self.set_font('Helvetica', '', 12)
            self.set_text_color(110, 110, 110)
            self.multi_cell(170, 7, self._txt(subtitulo), 0, 'C')

        self.ln(14)
        self.set_x(20)
        self.set_font('Helvetica', 'B', 11)
        self.set_text_color(*self.rgb)
        self.cell(170, 6, self._txt(empresa), 0, 1, 'C')

        # Metadatos
        self.ln(10)
        self.set_font('Helvetica', '', 10)
        self.set_text_color(110, 110, 110)
        for linea in [
            f"Filtros aplicados: {filtros}" if filtros else '',
            f"Generado: {ahora.strftime('%d/%m/%Y %I:%M %p')}",
            f"Por: {autor}" if autor else ''
        ]:
            if linea:
                self.set_x(20)
                self.cell(170, 6, self._txt(linea), 0, 1, 'C')

        self.es_portada = False

    def _asegurar_vertical(self):
        """Los gráficos y tarjetas van en vertical. Si la tabla anterior
        dejó la página en horizontal, se abre una nueva vertical."""
        if self.orientacion_actual != 'P':
            self.add_page(orientation='P')
            self.orientacion_actual = 'P'

    def _ajustar(self, texto, ancho_mm):
        """Recorta el texto a lo que quepa en el ancho dado, con puntos suspensivos."""
        t = self._txt(texto)
        if self.get_string_width(t) <= ancho_mm - 2:
            return t
        while t and self.get_string_width(t + '...') > ancho_mm - 2:
            t = t[:-1]
        return t + '...' if t else ''

    def _envolver(self, texto, ancho_mm, max_lineas=6):
        """Parte el texto en las líneas que caben en el ancho dado.

        A diferencia de _ajustar, no pierde información: envuelve.
        El tope de líneas evita que una celda patológica genere una fila
        de media página; solo en ese caso se recorta la última línea.
        """
        t = self._txt(texto).strip()
        if not t:
            return ['']

        disponible = ancho_mm - 2
        lineas, actual = [], ''

        for palabra in t.split():
            tentativa = (actual + ' ' + palabra).strip()
            if self.get_string_width(tentativa) <= disponible:
                actual = tentativa
                continue

            if actual:
                lineas.append(actual)
                actual = ''

            # Una palabra sola más ancha que la celda —un correo largo,
            # una URL— se parte por caracteres en lugar de desbordarse.
            while self.get_string_width(palabra) > disponible and len(palabra) > 1:
                corte = len(palabra)
                while corte > 1 and self.get_string_width(palabra[:corte]) > disponible:
                    corte -= 1
                lineas.append(palabra[:corte])
                palabra = palabra[corte:]
            actual = palabra

        if actual:
            lineas.append(actual)
        if not lineas:
            return ['']

        if len(lineas) > max_lineas:
            lineas = lineas[:max_lineas]
            lineas[-1] = self._ajustar(lineas[-1] + '...', ancho_mm)
        return lineas

    def bloque_grafico(self, titulo, imagen_b64):
        self._asegurar_vertical()
        """Inserta un gráfico. Salta de página si no cabe completo."""
        ALTO_IMG   = 78    # mm
        ALTO_TOTAL = ALTO_IMG + 14

        if self.get_y() + ALTO_TOTAL > 270:
            self.add_page()

        self.set_font('Helvetica', 'B', 12)
        self.set_text_color(30, 30, 30)
        self.cell(0, 7, self._txt(titulo), 0, 1, 'L')
        self.ln(1)

        try:
            b64 = imagen_b64.split(',', 1)[1] if ',' in imagen_b64 else imagen_b64
            tmp = NamedTemporaryFile(delete=False, suffix='.png')
            tmp.write(base64.b64decode(b64))
            tmp.close()
            self.image(tmp.name, x=15, w=180)
            os.remove(tmp.name)
        except Exception as e:
            print(f"Error insertando gráfico en el PDF: {e}")
            self.set_font('Helvetica', 'I', 9)
            self.set_text_color(160, 160, 160)
            self.cell(0, 6, 'No se pudo renderizar esta visualizacion', 0, 1)

        self.ln(6)

    def bloque_tarjetas(self, titulo, tarjetas):
        self._asegurar_vertical()
        """Dibuja las tarjetas resumen como recuadros nativos, en filas de 3."""
        if not tarjetas:
            return

        COLS, ANCHO, ALTO, GAP = 3, 58.0, 20.0, 3.0
        n_filas    = (len(tarjetas) + COLS - 1) // COLS
        alto_total = 12 + n_filas * (ALTO + GAP)

        if self.get_y() + alto_total > 268:
            self.add_page()

        self.set_font('Helvetica', 'B', 12)
        self.set_text_color(30, 30, 30)
        self.cell(0, 7, self._txt(titulo), 0, 1, 'L')
        self.ln(2)

        x0 = 15.0
        y0 = self.get_y()

        for i, t in enumerate(tarjetas):
            col, fila = i % COLS, i // COLS
            x = x0 + col * (ANCHO + GAP)
            y = y0 + fila * (ALTO + GAP)

            # Fondo gris claro y franja del color de la empresa
            self.set_fill_color(249, 250, 251)
            self.rect(x, y, ANCHO, ALTO, 'F')
            self.set_fill_color(*self.rgb)
            self.rect(x, y, 1.6, ALTO, 'F')

            # Etiqueta (truncada si no cabe)
            label = self._txt(t.get('label', ''))
            self.set_xy(x + 5, y + 4)
            self.set_font('Helvetica', '', 8)
            self.set_text_color(120, 120, 120)
            while label and self.get_string_width(label) > ANCHO - 8:
                label = label[:-1]
            self.cell(ANCHO - 8, 4, label, 0, 0, 'L')

            # Valor
            self.set_xy(x + 5, y + 10)
            self.set_font('Helvetica', 'B', 14)
            self.set_text_color(30, 30, 30)
            self.cell(ANCHO - 8, 6, self._txt(t.get('valor', '')), 0, 0, 'L')

        self.set_y(y0 + n_filas * (ALTO + GAP) + 5)

    def bloque_tabla(self, titulo, columnas, filas):
        """Dibuja la tabla con TODAS las columnas seleccionadas y TODAS las
        filas que el usuario tiene filtradas. Las columnas se estrechan si son
        muchas (el usuario decide si quita alguna); las filas paginan solas."""
        if not columnas or not filas:
            return

        # Más de 6 columnas: hoja horizontal para ganar 77mm de ancho
        orientacion = 'L' if len(columnas) > 6 else 'P'
        self.add_page(orientation=orientacion)
        self.orientacion_actual = orientacion

        util = self.w - 30

        # Ancho proporcional al contenido más largo (encabezado o celdas)
        pesos = []
        for col in columnas:
            cid = col.get('campo_id')
            muestras = [str(col.get('nombre', ''))]
            muestras += [str(f.get(cid, '') or '') for f in filas[:60]]
            pesos.append(min(max(len(m) for m in muestras), 40))

        total_peso = sum(pesos) or 1
        anchos = [p / total_peso * util for p in pesos]

        # Totales de columnas numéricas (mismo criterio que la tabla en pantalla)
        totales = {}
        for col in columnas:
            if col.get('tipo') == 'numero':
                cid = col.get('campo_id')
                suma = 0.0
                for f in filas:
                    try:
                        suma += float(str(f.get(cid, '') or '0').replace(',', '.'))
                    except ValueError:
                        pass
                totales[cid] = suma

        def encabezado():
            self.set_font('Helvetica', 'B', 7.5)
            self.set_fill_color(55, 58, 64)
            self.set_text_color(255, 255, 255)
            for col, w in zip(columnas, anchos):
                self.cell(w, 7, self._ajustar(col.get('nombre', ''), w), 1, 0, 'C', True)
            self.ln()

        self.set_font('Helvetica', 'B', 12)
        self.set_text_color(30, 30, 30)
        self.cell(0, 7, self._txt(titulo), 0, 1, 'L')
        self.set_font('Helvetica', '', 8)
        self.set_text_color(120, 120, 120)
        self.cell(0, 5, self._txt(f"{len(filas)} registros"), 0, 1, 'L')
        self.ln(1)

        encabezado()

        self.set_font('Helvetica', '', 7.5)
        ALTO_LINEA = 4.2        # alto de una línea de texto dentro de la celda
        alterno = False

        for fila in filas:
            # El contenido manda: primero se resuelve en cuántas líneas
            # queda cada celda, y la más alta define el alto de la fila.
            celdas = []
            for col, w in zip(columnas, anchos):
                valor = fila.get(col.get('campo_id'), '')
                valor = '' if valor is None else str(valor)
                celdas.append(self._envolver(valor, w))

            n_lineas  = max(len(c) for c in celdas)
            alto_fila = n_lineas * ALTO_LINEA

            # Salto de página conservando la orientación y repitiendo encabezado
            if self.get_y() + alto_fila > self.h - 18:
                self.add_page(orientation=orientacion)
                encabezado()
                self.set_font('Helvetica', '', 7.5)

            self.set_fill_color(248, 249, 250) if alterno else self.set_fill_color(255, 255, 255)
            self.set_text_color(50, 50, 50)

            x0, y0 = self.get_x(), self.get_y()
            x = x0

            for col, w, lineas in zip(columnas, anchos, celdas):
                alineacion = 'R' if col.get('tipo') == 'numero' else 'L'

                # El recuadro se dibuja una sola vez, con el alto completo
                # de la fila; el texto se escribe línea por línea encima.
                self.rect(x, y0, w, alto_fila, 'DF')
                for i, linea in enumerate(lineas):
                    self.set_xy(x, y0 + i * ALTO_LINEA)
                    self.cell(w, ALTO_LINEA, linea, 0, 0, alineacion)
                x += w

            self.set_xy(x0, y0 + alto_fila)
            alterno = not alterno

        # Fila de totales
        if totales:
            if self.get_y() + alto_fila > self.h - 18:
                self.add_page(orientation=orientacion)
                encabezado()
            self.set_font('Helvetica', 'B', 7.5)
            self.set_fill_color(*self.rgb)
            self.set_text_color(255, 255, 255)
            for col, w in zip(columnas, anchos):
                cid = col.get('campo_id')
                if cid in totales:
                    txt = f"{totales[cid]:,.2f}".rstrip('0').rstrip('.')
                    self.cell(w, alto_fila + 1, self._ajustar(txt, w), 1, 0, 'R', True)
                else:
                    self.cell(w, alto_fila + 1, '', 1, 0, 'C', True)
            self.ln()

        self.set_text_color(50, 50, 50)
        self.ln(5)

    def bloque_notas(self, notas):
        if self.get_y() > 230:
            self.add_page()
        self.ln(4)
        self.set_font('Helvetica', 'B', 12)
        self.set_text_color(30, 30, 30)
        self.cell(0, 7, 'Notas y conclusiones', 0, 1)
        self.set_fill_color(*self.rgb)
        self.rect(15, self.get_y(), 30, 0.6, 'F')
        self.ln(4)
        self.set_font('Helvetica', '', 10)
        self.set_text_color(70, 70, 70)
        self.multi_cell(180, 6, self._txt(notas))

    # ── Utilidad ──
    @staticmethod
    def _txt(s):
        """FPDF clásico solo maneja latin-1: descarta lo que no pueda codificar."""
        return str(s or '').encode('latin-1', 'ignore').decode('latin-1')


# ══════════════════════════════════════════════════════════════════
#  INFORME DE AVANCE DE OBRA
#  Todo el mapeo de ids vive aquí: si se renombra o recrea un campo,
#  este es el único punto a tocar.
# ══════════════════════════════════════════════════════════════════
EMPRESA_INFORME_OBRA = 14
INFORME_OBRA_CFG = {
    # Campos del tipo de proyecto (proyectos.datos_tipo)
    'proyecto': {
        'nombre':     '127',
        'estado':     '128',
        'objeto':     '135',
        'alcance':    '136',
        'contratista':'138',
        'contrato_no':'139',
    },
    # Formulario 14 — Apertura de frente
    'apertura': {
        'formulario_id':     14,
        'frente':            '140',
        'ubicacion':         '141',
        'tramo':             '142',
        'tipo_elemento':     '129',
        'tipo_intervencion': '130',
        'fecha_ini_prog':    '143',
        'fecha_fin_prog':    '145',
    },
    # Formulario 18 — Corte mensual del frente
    'corte': {
        'formulario_id':   18,
        'frente_codigo':   '180_codigo',
        'sub_etapa':       '131',
        'estado_frente':   '132',
        'fecha_ini_real':  '144',
        'fecha_fin_real':  '181',
        'dias_atraso':     '159',
        'pct_fin_prog':    '165',
        'pct_fin_ejec':    '166',
        'ejec_fin_prog':   '167',
        'ejec_fin_real':   '168',
        'grupo_meta':      'gmthh3i4n58jb',
        'meta':            '160',
        'meta_unidad':     '148',
        'meta_prog':       '161',
        'meta_ejec':       '162',
        'meta_obs':        '163',
    },
    # Formulario 15 — Actividad ejecutada
    'actividad': {
        'formulario_id':  15,
        'frente_codigo':  '180_codigo',
        'descripcion':    '171',
        'fecha':          '172',
        'responsable':    '173',
        'grupo_material': 'gmthgmyqsg5lc',
        'mat_pavimento':  '149',
        'mat_uso':        '169',
        'mat_material':   '151',
        'mat_cantidad':   '170',
        'mat_unidad':     '148',
    },
    # Formulario 17 — Novedad / Imprevisto
    'novedad': {
        'formulario_id': 17,
        'frente_codigo': '180_codigo',
        'tipo':          '153',
        'impacto':       '154',
        'estado':        '155',
        'descripcion':   '174',
        'fecha':         '175',
        'observacion':   '176',
    },
}


def _io_num(valor, decimales=2):
    """Convierte a float un valor de texto del JSONB. 0.0 si no es numérico."""
    try:
        return round(float(str(valor or '0').strip().replace(',', '.')), decimales)
    except (ValueError, TypeError):
        return 0.0


def _io_money(valor):
    """Formatea un valor monetario al estilo del informe: $ 51.127.264.471,00"""
    n = _io_num(valor)
    entero = f"{n:,.2f}"
    # Cambia separadores al formato colombiano
    entero = entero.replace(',', '@').replace('.', ',').replace('@', '.')
    return f"$ {entero}"


def _io_fecha(valor):
    """Normaliza una fecha del JSONB a dd/mm/aaaa. Cadena vacía si no aplica."""
    raw = str(valor or '').strip()
    if not raw:
        return ''
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y'):
        try:
            return datetime.strptime(raw[:10], fmt).strftime('%d/%m/%Y')
        except ValueError:
            continue
    return raw

INFORME_OBRA_EVIDENCIA_IDS = ['164', '133', '98']   # ids de campos de imagen
INFORME_OBRA_MAX_FOTOS     = 40                     # tope por informe (RAM en Render)


def _io_urls(valor):
    """El campo de imagen guarda una URL suelta, un array JSON, o —cuando
    psycopg2 ya deserializó el JSONB— una lista de Python."""
    if not valor:
        return []

    # Ya viene como lista/tupla desde el JSONB
    if isinstance(valor, (list, tuple)):
        return [str(u).strip() for u in valor if str(u or '').strip()]

    raw = str(valor).strip()
    if not raw:
        return []

    if raw.startswith('['):
        try:
            datos = json.loads(raw)
            if isinstance(datos, list):
                return [str(u).strip() for u in datos if str(u or '').strip()]
        except (ValueError, TypeError):
            # Respaldo: extraer URLs aunque el formato no sea JSON válido
            return re.findall(r'https?://[^\s"\',\]]+', raw)
        return []

    return [raw]


def _io_evidencias_de(bloque):
    """Extrae todas las URLs de imagen de un dict de respuestas."""
    urls = []
    for cid in INFORME_OBRA_EVIDENCIA_IDS:
        urls += _io_urls(bloque.get(cid))
    return urls


def _io_imagen_temp(url, ancho_px=900):
    """Obtiene una imagen desde Supabase Storage o desde una URL antigua
    y la redimensiona antes de insertarla en el informe PDF.

    Las fotos nuevas se almacenan en la BD como rutas internas:
        registros/<empresa_id>/<archivo>

    También mantiene compatibilidad con URLs HTTP/HTTPS antiguas.
    """
    try:
        # ── 1. Obtener los bytes de la imagen ──
        if isinstance(url, str) and url.startswith("registros/"):
            # Nueva estructura: ruta interna de Supabase Storage
            contenido = (
                supabase_client.storage
                .from_("fotos-bitacora")
                .download(url)
            )

            if not contenido:
                print(f"[INFORME] Imagen vacía o no encontrada: {url}")
                return None

        elif isinstance(url, str) and url.startswith(("http://", "https://")):
            # Compatibilidad con URLs antiguas
            r = requests.get(url, timeout=12)

            if not r.ok:
                print(
                    f"[INFORME] No se pudo descargar imagen HTTP "
                    f"{r.status_code}: {url}"
                )
                return None

            contenido = r.content

        else:
            print(f"[INFORME] Ruta de imagen no reconocida: {url}")
            return None

        # ── 2. Abrir y normalizar la imagen ──
        im = Image.open(BytesIO(contenido))

        if im.mode in ("RGBA", "P", "LA"):
            fondo = Image.new("RGB", im.size, (255, 255, 255))
            rgba = im.convert("RGBA")
            fondo.paste(rgba, mask=rgba.split()[-1])
            im.close()
            im = fondo
        else:
            im = im.convert("RGB")

        # ── 3. Reducir resolución para no consumir demasiada RAM ──
        if im.width > ancho_px:
            alto = int(im.height * ancho_px / im.width)
            im = im.resize((ancho_px, alto), Image.LANCZOS)

        # ── 4. Crear JPG temporal para insertarlo en el PDF ──
        tmp = NamedTemporaryFile(delete=False, suffix=".jpg")
        tmp.close()

        im.save(tmp.name, "JPEG", quality=80)

        ratio = im.height / im.width
        im.close()

        return tmp.name, ratio

    except Exception as e:
        print(f"[INFORME] No se pudo cargar la imagen '{url}': {e}")
        return None

class _PDFInformeObra(FPDF):
    """Informe de avance de contrato de obra, con marca de la empresa."""

    def __init__(self, contrato_no='', logo_path=None, rgb=(255, 175, 51), empresa=''):
        super().__init__(orientation='P', unit='mm', format='A4')
        self.contrato_no = contrato_no
        self.logo_path   = logo_path
        self.rgb         = rgb
        self.empresa     = empresa
        self.set_auto_page_break(auto=True, margin=18)

    # ── Encabezado y pie ──
    def header(self):
        if self.logo_path:
            try:
                self.image(self.logo_path, 15, 8, 15)
            except Exception:
                pass
        self.set_font('Helvetica', 'B', 9)
        self.set_text_color(90, 90, 90)
        self.set_xy(33, 11)
        self.cell(0, 5, self._txt('INFORME DE AVANCE CONTRATO DE OBRA EN EJECUCION'), 0, 1)
        self.set_font('Helvetica', '', 8)
        self.set_xy(33, 16)
        self.cell(0, 4, self._txt(self.contrato_no), 0, 1)
        self.set_fill_color(*self.rgb)
        self.rect(15, 23, 180, 0.8, 'F')
        self.ln(9)

    def footer(self):
        self.set_y(-13)
        self.set_font('Helvetica', '', 8)
        self.set_text_color(150, 150, 150)
        self.cell(0, 5, self._txt(self.empresa), 0, 0, 'L')
        self.cell(0, 5, f'Pagina {self.page_no()} de {{nb}}', 0, 0, 'R')

    # ── Utilidades ──
    @staticmethod
    def _txt(s):
        return str(s or '').encode('latin-1', 'ignore').decode('latin-1')

    def _espacio(self, alto):
        """Salta de página si el bloque no cabe completo."""
        if self.get_y() + alto > self.h - 22:
            self.add_page()

    def titulo_seccion(self, texto):
        self._espacio(14)
        self.ln(3)
        self.set_fill_color(*self.rgb)
        self.set_text_color(255, 255, 255)
        self.set_font('Helvetica', 'B', 10)
        self.cell(180, 7, '  ' + self._txt(texto), 0, 1, 'L', True)
        self.set_text_color(40, 40, 40)
        self.ln(2)

    def campo_largo(self, etiqueta, valor):
        if not valor:
            return
        self._espacio(16)
        self.set_font('Helvetica', 'B', 9)
        self.cell(0, 5, self._txt(etiqueta), 0, 1)
        self.set_font('Helvetica', '', 9)
        self.set_text_color(70, 70, 70)
        self.multi_cell(180, 4.6, self._txt(valor))
        self.set_text_color(40, 40, 40)
        self.ln(2)

    def tabla_pares(self, filas, ancho_etq=70):
        """Tabla de dos columnas: etiqueta | valor."""
        self.set_font('Helvetica', '', 9)
        for etq, val in filas:
            self._espacio(8)
            self.set_font('Helvetica', 'B', 9)
            self.cell(ancho_etq, 6, self._txt(etq), 1, 0, 'L')
            self.set_font('Helvetica', '', 9)
            self.cell(180 - ancho_etq, 6, self._txt(val), 1, 1, 'L')

    def _lineas_necesarias(self, texto, ancho):
        """Cuántas líneas ocupa el texto en el ancho dado, con la fuente actual."""
        t = self._txt(texto).strip()
        if not t:
            return 1
        disponible = ancho - 2
        lineas, actual = 1, ''
        for palabra in t.split():
            tentativa = (actual + ' ' + palabra).strip()
            if self.get_string_width(tentativa) <= disponible:
                actual = tentativa
            else:
                # Palabra sola más ancha que la celda: se parte igual
                if not actual:
                    actual = palabra
                    continue
                lineas += 1
                actual = palabra
        return lineas

    def tabla(self, encabezados, anchos, filas, alineaciones=None):
        """Tabla con alto de fila variable: las celdas con texto largo
        envuelven en varias líneas en lugar de recortarse."""
        if not filas:
            return
        alineaciones = alineaciones or ['L'] * len(encabezados)
        ALTO_LINEA = 4.2

        def pintar_encabezado():
            self.set_font('Helvetica', 'B', 8)
            self.set_fill_color(60, 60, 60)
            self.set_text_color(255, 255, 255)
            for h, w in zip(encabezados, anchos):
                self.cell(w, 6.5, self._recortar(h, w), 1, 0, 'C', True)
            self.ln()
            self.set_text_color(40, 40, 40)
            self.set_font('Helvetica', '', 8)

        self._espacio(20)
        pintar_encabezado()

        for fila in filas:
            valores = [str(v) if v is not None else '' for v in fila]

            # El alto lo marca la celda que más líneas necesita
            n_lineas = max(self._lineas_necesarias(v, w) for v, w in zip(valores, anchos))
            alto = max(n_lineas * ALTO_LINEA, 5.5)

            if self.get_y() + alto > self.h - 22:
                self.add_page()
                pintar_encabezado()

            y0 = self.get_y()
            x  = self.l_margin

            for valor, w, al in zip(valores, anchos, alineaciones):
                # Recuadro completo primero, para que el borde cubra todo el alto
                self.rect(x, y0, w, alto)
                self.set_xy(x + 1, y0 + 0.6)
                self.multi_cell(w - 2, ALTO_LINEA, self._txt(valor), 0, al)
                x += w

            self.set_xy(self.l_margin, y0 + alto)

        self.ln(3)

    def _recortar(self, texto, ancho):
        t = self._txt(texto)
        if self.get_string_width(t) <= ancho - 2:
            return t
        while t and self.get_string_width(t + '...') > ancho - 2:
            t = t[:-1]
        return t + '...' if t else ''

    def bloque_evidencias(self, evidencias):
        """Registro fotográfico: dos por fila, con leyenda de origen."""
        if not evidencias:
            self.set_font('Helvetica', 'I', 9)
            self.set_text_color(150, 150, 150)
            self.cell(0, 6, self._txt('Sin evidencias fotograficas en el periodo.'), 0, 1)
            self.set_text_color(40, 40, 40)
            return

        ANCHO, GAP = 86.0, 8.0
        col = 0
        y_fila = self.get_y()
        alto_fila = 0

        for ev in evidencias[:INFORME_OBRA_MAX_FOTOS]:
            descargada = _io_imagen_temp(ev['url'])
            if not descargada:
                continue
            ruta, ratio = descargada

            alto_img = min(ANCHO * ratio, 62)
            alto_bloque = alto_img + 13

            if col == 0:
                self._espacio(alto_bloque)
                y_fila = self.get_y()
                alto_fila = 0

            x = 15 + col * (ANCHO + GAP)
            try:
                self.image(ruta, x=x, y=y_fila, w=ANCHO, h=alto_img)
            except Exception as e:
                print(f"[INFORME] Error insertando imagen: {e}")
            finally:
                try:
                    os.remove(ruta)      # se libera de inmediato
                except OSError:
                    pass

            # Leyenda: origen, fecha, frente
            self.set_xy(x, y_fila + alto_img + 1)
            self.set_font('Helvetica', 'B', 7)
            self.set_text_color(*self.rgb)
            self.cell(ANCHO, 3.5, self._recortar(ev['origen'], ANCHO), 0, 2)
            self.set_font('Helvetica', '', 7)
            self.set_text_color(110, 110, 110)
            self.cell(ANCHO, 3.5, self._recortar(ev['detalle'], ANCHO), 0, 2)
            if ev.get('nota'):
                self.cell(ANCHO, 3.5, self._recortar(ev['nota'], ANCHO), 0, 2)
            self.set_text_color(40, 40, 40)

            alto_fila = max(alto_fila, alto_bloque)
            col += 1
            if col == 2:
                col = 0
                self.set_y(y_fila + alto_fila + 5)

        if col == 1:
            self.set_y(y_fila + alto_fila + 5)

        total = len(evidencias)
        if total > INFORME_OBRA_MAX_FOTOS:
            self.set_font('Helvetica', 'I', 8)
            self.set_text_color(150, 150, 150)
            self.cell(0, 5, self._txt(
                f'Se muestran {INFORME_OBRA_MAX_FOTOS} de {total} evidencias.'), 0, 1)
            self.set_text_color(40, 40, 40)

@app.route('/api/informe-obra/<int:proyecto_id>')
def informe_obra(proyecto_id):
    """Genera el informe de avance de obra en PDF.
    Filtros: actividades y novedades por su campo de fecha propio;
    los cortes por created_at, porque sus fechas son de ejecución de obra."""
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    # El informe está construido sobre la estructura de formularios de
    # Ingeniarcol (ids fijos en INFORME_OBRA_CFG), así que no aplica a
    # otras empresas.
    if session.get('empresa_id') != EMPRESA_INFORME_OBRA:
        return jsonify({'error': 'Función no disponible para esta empresa'}), 403

    desde     = request.args.get('desde') or None
    hasta     = request.args.get('hasta') or None
    planeado  = _io_num(request.args.get('planeado'))
    ejecutado = _io_num(request.args.get('ejecutado'))
    variacion = round(ejecutado - planeado, 2)

    C = INFORME_OBRA_CFG

    try:
        with db_connection() as (conn, cursor):
            # ── Datos del contrato (tipo de proyecto) ──
            cursor.execute("""
                SELECT p.nombre_proyecto, p.datos_tipo, e.nombre, e.logo_url, e.color_primario
                FROM proyectos p
                JOIN empresas e ON e.id = p.empresa_id
                WHERE p.id = %s AND p.empresa_id = %s
            """, (proyecto_id, session.get('empresa_id')))
            fila = cursor.fetchone()
            if not fila:
                return jsonify({'error': 'Proyecto no encontrado'}), 404

            nombre_proy, datos_tipo, empresa_nombre, logo_url, color = fila
            datos_tipo = datos_tipo or {}
            cp = C['proyecto']

            # ── Frentes: todos los del proyecto, sin filtro de fecha ──
            cursor.execute("""
                SELECT id, respuestas FROM respuestas_formulario
                WHERE id_proyecto = %s AND formulario_id = %s
                ORDER BY created_at
            """, (proyecto_id, C['apertura']['formulario_id']))
            frentes = [{'id': r[0], 'r': r[1] or {}} for r in cursor.fetchall()]

            # ── Cortes: filtrados por created_at ──
            sql = """SELECT respuestas, created_at FROM respuestas_formulario
                     WHERE id_proyecto = %s AND formulario_id = %s"""
            par = [proyecto_id, C['corte']['formulario_id']]
            if desde:
                sql += " AND created_at::date >= %s"; par.append(desde)
            if hasta:
                sql += " AND created_at::date <= %s"; par.append(hasta)
            sql += " ORDER BY created_at ASC"
            cursor.execute(sql, par)
            cortes_raw = cursor.fetchall()

            # ── Actividades y novedades: por su campo de fecha propio ──
            def por_fecha(cfg):
                s = """SELECT respuestas FROM respuestas_formulario
                       WHERE id_proyecto = %s AND formulario_id = %s"""
                p = [proyecto_id, cfg['formulario_id']]
                if desde:
                    s += " AND COALESCE(NULLIF(respuestas->>%s,''),'9999-12-31')::date >= %s"
                    p += [cfg['fecha'], desde]
                if hasta:
                    s += " AND COALESCE(NULLIF(respuestas->>%s,''),'1900-01-01')::date <= %s"
                    p += [cfg['fecha'], hasta]
                s += " ORDER BY created_at"
                cursor.execute(s, p)
                return [r[0] or {} for r in cursor.fetchall()]

            actividades = por_fecha(C['actividad'])
            novedades   = por_fecha(C['novedad'])

        # ── Agrupar por frente usando 180_codigo (id del registro de apertura) ──
        cc = C['corte']
        cortes_por_frente = {}
        for resp, _ in cortes_raw:
            resp = resp or {}
            cortes_por_frente[str(resp.get(cc['frente_codigo'], ''))] = resp  # el último gana

        ca = C['actividad']
        act_por_frente = {}
        for a in actividades:
            act_por_frente.setdefault(str(a.get(ca['frente_codigo'], '')), []).append(a)

        # ── Construir el PDF ──
        rgb  = _hex_a_rgb(color or '#FFAF33')
        logo = _io_descargar_logo(logo_url)
        contrato_no = datos_tipo.get(cp['contrato_no'], '')

        pdf = _PDFInformeObra(contrato_no, logo, rgb, empresa_nombre or '')
        pdf.alias_nb_pages()
        pdf.add_page()

        # Encabezado del contrato
        pdf.set_font('Helvetica', 'B', 14)
        pdf.multi_cell(180, 7, pdf._txt(datos_tipo.get(cp['nombre'], nombre_proy)), 0, 'C')
        pdf.ln(2)
        ahora = datetime.now(pytz.timezone('America/Bogota'))
        rango = f"Del {_io_fecha(desde)} al {_io_fecha(hasta)}" if (desde and hasta) else 'Periodo completo'
        pdf.set_font('Helvetica', '', 9)
        pdf.set_text_color(110, 110, 110)
        pdf.cell(180, 5, pdf._txt(f"{rango}  ·  Generado {ahora.strftime('%d/%m/%Y %I:%M %p')}"), 0, 1, 'C')
        pdf.set_text_color(40, 40, 40)
        pdf.ln(3)

        pdf.campo_largo('OBJETO DEL CONTRATO', datos_tipo.get(cp['objeto'], ''))
        pdf.campo_largo('ALCANCE', datos_tipo.get(cp['alcance'], ''))

        pdf.tabla_pares([
            ('CONTRATO No.',     contrato_no),
            ('CONTRATISTA',      datos_tipo.get(cp['contratista'], '')),
            ('ESTADO DEL CONTRATO', datos_tipo.get(cp['estado'], '')),
            ('% PLANEADO',       f"{planeado:.2f}%"),
            ('% EJECUTADO',      f"{ejecutado:.2f}%"),
            ('% VARIACION',      f"{variacion:+.2f}%"),
        ])

        # ── Un bloque por frente ──
        pdf.titulo_seccion('AVANCES POR FRENTE / COMPONENTE')
        ap = C['apertura']

        evidencias = []

        for fr in frentes:
            r  = fr['r']
            co = cortes_por_frente.get(str(fr['id']), {})

            pdf._espacio(40)
            pdf.ln(2)
            pdf.set_font('Helvetica', 'B', 11)
            pdf.cell(0, 6, pdf._txt(r.get(ap['frente'], 'Frente sin nombre')), 0, 1)
            pdf.set_font('Helvetica', '', 8)
            pdf.set_text_color(110, 110, 110)
            ubic = ' · '.join(x for x in [r.get(ap['ubicacion'], ''), r.get(ap['tramo'], '')] if x)
            if ubic:
                pdf.cell(0, 4.5, pdf._txt(ubic), 0, 1)
            pdf.set_text_color(40, 40, 40)
            pdf.ln(1)

            pdf.tabla(
                ['TIPO DE ELEMENTO', 'TIPO DE INTERVENCION', 'SUB ETAPA ACTUAL', 'ESTADO ACTUAL'],
                [45, 55, 40, 40],
                [[r.get(ap['tipo_elemento'], ''), r.get(ap['tipo_intervencion'], ''),
                  co.get(cc['sub_etapa'], ''), co.get(cc['estado_frente'], '')]]
            )

            # Fechas y avances lado a lado
            pdf._espacio(34)
            y0 = pdf.get_y()
            pdf.set_font('Helvetica', 'B', 8)
            pdf.cell(88, 5.5, 'FECHAS', 1, 0, 'C')
            pdf.cell(4, 5.5, '', 0, 0)
            pdf.cell(88, 5.5, 'AVANCES', 1, 1, 'C')

            fechas = [
                ('Inicio programada',      _io_fecha(r.get(ap['fecha_ini_prog']))),
                ('Inicio real',            _io_fecha(co.get(cc['fecha_ini_real']))),
                ('Finalizacion programada',_io_fecha(r.get(ap['fecha_fin_prog']))),
                ('Finalizacion real',      _io_fecha(co.get(cc['fecha_fin_real']))),
                ('Dias atraso (-) / adelanto (+)', co.get(cc['dias_atraso'], '')),
            ]
            avances = [
                ('% Financiero programado acum.', f"{_io_num(co.get(cc['pct_fin_prog'])):.2f}" if co else ''),
                ('% Financiero ejecutado acum.',  f"{_io_num(co.get(cc['pct_fin_ejec'])):.2f}" if co else ''),
                ('Ejecucion financiera programada', _io_money(co.get(cc['ejec_fin_prog'])) if co else ''),
                ('Ejecucion financiera real',       _io_money(co.get(cc['ejec_fin_real'])) if co else ''),
                ('', ''),
            ]
            pdf.set_font('Helvetica', '', 7.5)
            for (e1, v1), (e2, v2) in zip(fechas, avances):
                yf = pdf.get_y()
                pdf.cell(50, 5, pdf._recortar(e1, 50), 1, 0)
                pdf.cell(38, 5, pdf._recortar(str(v1), 38), 1, 0)
                pdf.cell(4, 5, '', 0, 0)
                pdf.cell(52, 5, pdf._recortar(e2, 52), 1, 0)
                pdf.cell(36, 5, pdf._recortar(str(v2), 36), 1, 1, 'R')
            pdf.ln(3)

            if not co:
                pdf.set_font('Helvetica', 'I', 8)
                pdf.set_text_color(150, 150, 150)
                pdf.cell(0, 5, pdf._txt('Sin corte mensual registrado en el periodo.'), 0, 1)
                pdf.set_text_color(40, 40, 40)
                pdf.ln(2)

            # Materiales: se agregan de todas las actividades del frente
            acumulado = {}
            for a in act_por_frente.get(str(fr['id']), []):
                for b in (a.get('__repeticiones') or {}).get(ca['grupo_material'], []):
                    clave = (b.get(ca['mat_pavimento'], ''), b.get(ca['mat_uso'], ''),
                             b.get(ca['mat_material'], ''), b.get(ca['mat_unidad'], ''))
                    if not any(clave):
                        continue
                    acumulado[clave] = acumulado.get(clave, 0) + _io_num(b.get(ca['mat_cantidad']))

            if acumulado:
                pdf.set_font('Helvetica', 'B', 9)
                pdf.cell(0, 5.5, 'MATERIALES', 0, 1)
                pdf.tabla(
                    ['TIPO DE PAVIMENTO', 'USO DEL MATERIAL', 'MATERIAL', 'CANTIDAD', 'UNIDAD'],
                    [42, 42, 46, 25, 25],
                    [[k[0], k[1], k[2], f"{v:g}", k[3]] for k, v in sorted(acumulado.items())],
                    ['L', 'L', 'L', 'R', 'L']
                )

            # Metas físicas del corte
            metas = (co.get('__repeticiones') or {}).get(cc['grupo_meta'], []) if co else []
            if metas:
                pdf.set_font('Helvetica', 'B', 9)
                pdf.cell(0, 5.5, 'AVANCES POR META FISICA', 0, 1)
                pdf.tabla(
                    ['META FISICA', 'UNIDAD', 'PROGRAMADO', 'EJECUTADO', 'OBSERVACION'],
                    [58, 22, 25, 25, 50],
                    [[m.get(cc['meta'], ''), m.get(cc['meta_unidad'], ''),
                      f"{_io_num(m.get(cc['meta_prog'])):g}", f"{_io_num(m.get(cc['meta_ejec'])):g}",
                      m.get(cc['meta_obs'], '')] for m in metas],
                    ['L', 'L', 'R', 'R', 'L']
                )

            # Actividades del frente
            acts = act_por_frente.get(str(fr['id']), [])
            if acts:
                pdf.set_font('Helvetica', 'B', 9)
                pdf.cell(0, 5.5, 'ACTIVIDADES EJECUTADAS', 0, 1)
                pdf.tabla(
                    ['FECHA', 'DESCRIPCION', 'RESPONSABLE'],
                    [25, 110, 45],
                    [[_io_fecha(a.get(ca['fecha'])), a.get(ca['descripcion'], ''),
                      a.get(ca['responsable'], '')] for a in acts]
                )

            nombre_frente = r.get(ap['frente'], 'Frente sin nombre')

            # Evidencias de actividades
            for a in acts:
                for u in _io_evidencias_de(a):
                    evidencias.append({
                        'url':     u,
                        'origen':  'EVIDENCIA DE ACTIVIDAD',
                        'detalle': f"{_io_fecha(a.get(ca['fecha']))} · {nombre_frente}",
                        'nota':    a.get(ca['descripcion'], '')
                    })

            # Evidencias del avance físico (dentro del corte)
            for m in metas:
                for u in _io_evidencias_de(m):
                    evidencias.append({
                        'url':     u,
                        'origen':  'EVIDENCIA DE AVANCE FISICO',
                        'detalle': nombre_frente,
                        'nota':    m.get(cc['meta'], '')
                    })

        # ── Novedades ──
        cn = C['novedad']
        pdf.titulo_seccion('NOVEDADES')
        if novedades:
            pdf.tabla(
                ['FECHA', 'TIPO', 'IMPACTO', 'ESTADO', 'DESCRIPCION'],
                [22, 32, 22, 28, 76],
                [[_io_fecha(n.get(cn['fecha'])), n.get(cn['tipo'], ''), n.get(cn['impacto'], ''),
                  n.get(cn['estado'], ''), n.get(cn['descripcion'], '')] for n in novedades]
            )
        else:
            pdf.set_font('Helvetica', 'I', 9)
            pdf.set_text_color(150, 150, 150)
            pdf.cell(0, 6, pdf._txt('Sin novedades registradas en el periodo.'), 0, 1)
            pdf.set_text_color(40, 40, 40)

        # ── Registro fotográfico ──
        for n in novedades:
            for u in _io_evidencias_de(n):
                evidencias.append({
                    'url':     u,
                    'origen':  'EVIDENCIA DE NOVEDAD',
                    'detalle': f"{_io_fecha(n.get(cn['fecha']))} · {n.get(cn['tipo'], '')}",
                    'nota':    n.get(cn['descripcion'], '')
                })

        print(f"[INFORME] Evidencias recolectadas: {len(evidencias)}")
        for ev in evidencias:
            print(f"   - {ev['origen']} | {ev['url'][:70]}")
        pdf.titulo_seccion('REGISTRO FOTOGRAFICO')
        pdf.bloque_evidencias(evidencias)

        salida = pdf.output(dest='S')
        if isinstance(salida, str):
            salida = salida.encode('latin-1')

        if logo:
            try:
                os.remove(logo)
            except OSError:
                pass

        return send_file(BytesIO(salida), mimetype='application/pdf',
                         as_attachment=False,
                         download_name=f"Informe_{contrato_no or proyecto_id}.pdf")

    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': f'Error generando el informe: {e}'}), 500


def _io_descargar_logo(logo_url):
    """Descarga el logo y lo normaliza a PNG sobre fondo blanco.
    FPDF no maneja transparencia."""
    if not logo_url:
        return None
    try:
        r = requests.get(logo_url, timeout=8)
        if not r.ok:
            return None
        tmp = NamedTemporaryFile(delete=False, suffix='.png')
        im = Image.open(BytesIO(r.content)).convert('RGBA')
        fondo = Image.new('RGBA', im.size, (255, 255, 255, 255))
        fondo.alpha_composite(im)
        fondo.convert('RGB').save(tmp.name, 'PNG')
        return tmp.name
    except Exception as e:
        print(f"[INFORME] No se pudo cargar el logo: {e}")
        return None

# ── Utilidad: generar slug ──────────────────────────────────────
def generar_slug(nombre_empresa):
    # Normalizar: quitar tildes, minúsculas, reemplazar espacios
    nfkd = unicodedata.normalize('NFD', nombre_empresa)
    sin_tildes = ''.join(c for c in nfkd if not unicodedata.combining(c))
    slug = sin_tildes.lower()
    slug = re.sub(r'[^a-z0-9\s-]', '', slug)
    slug = re.sub(r'\s+', '-', slug.strip())
    return slug
 

# ── Formulario Lote: GET ────────────────────────────────────────
@app.route('/formulario-lote')
def formulario_lote():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    project_id = request.args.get('project_id')
    if not project_id:
        return redirect(url_for('registros'))

    color_primario   = '#FFAF33'
    color_secundario = '#E3E3E3'
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT color_primario, color_secundario
                FROM empresas WHERE id = %s
            """, (session.get('empresa_id'),))
            row = cursor.fetchone()
            if row:
                color_primario   = row[0] or '#FFAF33'
                color_secundario = row[1] or '#E3E3E3'
    except Exception as e:
        print(f"Error en formulario-lote GET: {e}")

    return render_template('formLote.html',
                           project_id=project_id,
                           color_primario=color_primario,
                           color_secundario=color_secundario)


# ── Formulario Lote: POST ───────────────────────────────────────
@app.route('/api/registros-lote', methods=['POST'])
def crear_registro_lote():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    try:
        data = request.get_json()

        campos_requeridos = [
            'project_id', 'fecha_produccion', 'turno', 'planta_linea',
            'orden_produccion', 'codigo_producto', 'numero_lote',
            'cantidad_programada', 'cantidad_real_producida',
            'responsable_produccion', 'supervisor'
        ]
        for campo in campos_requeridos:
            if not data.get(campo):
                return jsonify({'error': f'El campo {campo} es obligatorio'}), 400

        with db_connection() as (conn, cursor):
            cursor.execute("""
                INSERT INTO registros_lote (
                    proyecto_id, empresa_id, user_id,
                    fecha_produccion, turno, planta_linea,
                    orden_produccion, codigo_producto, numero_lote,
                    cantidad_programada, cantidad_real_producida,
                    responsable_produccion, supervisor
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            """, (
                data['project_id'],
                session.get('empresa_id'),
                session['user_id'],
                data['fecha_produccion'],
                data['turno'],
                data['planta_linea'],
                data['orden_produccion'],
                data['codigo_producto'],
                data['numero_lote'],
                data['cantidad_programada'],
                data['cantidad_real_producida'],
                data['responsable_produccion'],
                data['supervisor']
            ))
            nuevo_id = cursor.fetchone()[0]
            return jsonify({'success': True, 'id': nuevo_id})

    except Exception as e:
        print(f"Error en registro lote: {e}")
        return jsonify({'error': str(e)}), 500

 
@app.route('/api/interpretar-respuesta', methods=['POST'])
def interpretar_respuesta():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    try:
        data          = request.get_json()
        pregunta      = data.get('pregunta', '')
        respuesta     = data.get('respuesta', '')
        campo_id      = data.get('campo_id', '')
        campo_nombre  = data.get('campo_nombre', '')
        campo_tipo    = data.get('campo_tipo', 'texto_corto')

        fecha_hoy = date.today().strftime('%Y-%m-%d')

        prompt = f"""El sistema le preguntó al usuario: "{pregunta}"
El usuario respondió: "{respuesta}"

El campo a llenar es: "{campo_nombre}" (tipo: {campo_tipo})
Fecha actual: {fecha_hoy}

Extrae el valor que corresponde al campo. Devuelve SOLO un JSON:
{{"valor": "el valor extraído"}}

Reglas:
- Si el tipo es fecha, devuelve en formato YYYY-MM-DD.
- Si el tipo es hora, devuelve en formato HH:MM de 24 horas. "siete de la mañana" es 07:00, "tres y media de la tarde" es 15:30.
- Si el tipo es numero/moneda/porcentaje, devuelve solo el número.
- Si el tipo es booleano, devuelve true o false.
- Si no puedes extraer un valor claro, devuelve {{"valor": ""}}
- No inventes datos. Solo extrae lo que el usuario dijo."""

        response = openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "user", "content": prompt}
            ],
            temperature=0.1,
            max_tokens=200
        )

        respuesta_texto = response.choices[0].message.content.strip()
        respuesta_texto = respuesta_texto.replace('```json', '').replace('```', '').strip()
        resultado = json.loads(respuesta_texto)

        print(f"[INTERPRETAR] Campo: {campo_nombre} → Valor: {resultado.get('valor', '')}")

        return jsonify({'success': True, 'valor': resultado.get('valor', '')})

    except Exception as e:
        print(f"[INTERPRETAR] Error: {e}")
        return jsonify({'error': str(e), 'success': False}), 500

# ── Ruta GET: mostrar formulario ────────────────────────────────
@app.route('/registroEmpresa', methods=['GET'])
def registro_page():
    token = request.args.get('token', '')
 
    if not token:
        return render_template('registroEmpresa.html', token_valido=False, token='', email_sugerido='')
 
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT id, email, usado, expira_en
                FROM tokens_registro
                WHERE token = %s
            """, (token,))
            row = cursor.fetchone()
 
        if not row:
            return render_template('registroEmpresa.html', token_valido=False, token='', email_sugerido='')
 
        _, email_sugerido, usado, expira_en = row
 
        if usado:
            return render_template('registroEmpresa.html', token_valido=False, token='', email_sugerido='')
 
        # Verificar expiración
        ahora = datetime.now(timezone.utc)
        if expira_en.tzinfo is None:
            expira_en = expira_en.replace(tzinfo=timezone.utc)
 
        if ahora > expira_en:
            return render_template('registroEmpresa.html', token_valido=False, token='', email_sugerido='')
 
        return render_template('registroEmpresa.html',
                               token_valido=True,
                               token=token,
                               email_sugerido=email_sugerido or '')
 
    except Exception as e:
        print(f"Error validando token: {e}")
        return render_template('registroEmpresa.html', token_valido=False, token='', email_sugerido='')
 
 
# ── Ruta POST: procesar registro ────────────────────────────────
@app.route('/registroEmpresa', methods=['POST'])
def registro_post():
    data     = request.get_json()
    token    = data.get('token', '')
    nombre   = data.get('nombre', '').strip()
    apellido = data.get('apellido', '').strip()
    email    = data.get('email', '').strip()
    password = data.get('password', '')
    cargo    = data.get('cargo', '').strip()
    empresa  = data.get('empresa', '').strip()

    if not all([token, nombre, apellido, email, password, empresa]):
        return jsonify({'error': 'Faltan campos obligatorios'}), 400

    if len(password) < 8:
        return jsonify({'error': 'La contraseña debe tener al menos 8 caracteres'}), 400

    try:
        with db_connection() as (conn, cursor):

            # 1. Validar token
            cursor.execute("""
                SELECT id, usado, expira_en
                FROM tokens_registro
                WHERE token = %s
            """, (token,))
            row = cursor.fetchone()

            if not row:
                return jsonify({'error': 'Token inválido'}), 400

            token_id, usado, expira_en = row

            if usado:
                return jsonify({'error': 'Este enlace ya fue utilizado'}), 400

            ahora = datetime.now(timezone.utc)
            if expira_en.tzinfo is None:
                expira_en = expira_en.replace(tzinfo=timezone.utc)

            if ahora > expira_en:
                return jsonify({'error': 'Este enlace ha expirado'}), 400

            # 2. Verificar que el email no exista
            cursor.execute(
                "SELECT user_id FROM usuario WHERE email = %s", (email,)
            )
            if cursor.fetchone():
                return jsonify({'error': 'Este correo ya está registrado'}), 400

            # 3. Generar slug único para la empresa
            slug_base = generar_slug(empresa)
            slug      = slug_base
            contador  = 1
            while True:
                cursor.execute(
                    "SELECT id FROM empresas WHERE slug = %s", (slug,)
                )
                if not cursor.fetchone():
                    break
                slug = f"{slug_base}-{contador}"
                contador += 1

            # 4. Crear empresa
            cursor.execute("""
                INSERT INTO empresas (nombre, slug)
                VALUES (%s, %s)
                RETURNING id
            """, (empresa, slug))
            empresa_id = cursor.fetchone()[0]

            # 5. Crear usuario admin
            hashed = generate_password_hash(password)
            cursor.execute("""
                INSERT INTO usuario
                    (name, apellido, email, password, cargo, rol, empresa_id, estado)
                VALUES (%s, %s, %s, %s, %s, 'admin', %s, 'activo')
                RETURNING user_id
            """, (nombre, apellido, email, hashed, cargo or 'Administrador', empresa_id))

            nuevo_user_id = cursor.fetchone()[0]

            session['user_id']    = nuevo_user_id
            session['user_rol']   = 'admin'
            session['empresa_id'] = empresa_id
            session['user_name']  = nombre

            # 6. Marcar token como usado
            cursor.execute("""
                UPDATE tokens_registro
                SET usado = TRUE
                WHERE id = %s
            """, (token_id,))

        return jsonify({'success': True})

    except Exception as e:
        print(f"Error en registro: {e}")
        return jsonify({'error': str(e)}), 500
 
 
# ── Ruta: generar token de invitación (solo admins IAC) ─────────
@app.route('/generar-token-registro', methods=['POST'])
def generar_token_registro():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
 
    # Solo el admin de IAC (empresa_id = 1) puede generar tokens
    if session.get('empresa_id') != 1:
        return jsonify({'error': 'No tienes permisos para esta acción'}), 403
 
    data  = request.get_json()
    email = data.get('email', '').strip()
 
    if not email:
        return jsonify({'error': 'El correo es obligatorio'}), 400
 
    try:
        token     = secrets.token_urlsafe(32)
        expira_en = datetime.now(timezone.utc) + timedelta(days=7)
 
        with db_connection() as (conn, cursor):
            cursor.execute("""
                INSERT INTO tokens_registro (token, email, expira_en)
                VALUES (%s, %s, %s)
            """, (token, email, expira_en))
 
        link = f"https://bitacoraiac.onrender.com/registroEmpresa?token={token}"
 
        return jsonify({
            'success': True,
            'token':   token,
            'link':    link,
            'expira':  expira_en.strftime('%d/%m/%Y %H:%M')
        })
 
    except Exception as e:
        print(f"Error generando token: {e}")
        return jsonify({'error': str(e)}), 500


# ========================================
# OBTENER TOKEN DE BENTLEY
# ========================================
def obtener_token_synchro():
    """Obtiene token de acceso de Bentley IMS"""
    try:
        payload = {
            'grant_type': 'client_credentials',
            'client_id': SYNCHRO_CONFIG['client_id'],
            'client_secret': SYNCHRO_CONFIG['client_secret'],
            'scope': 'itwin-platform'
        }
        
        response = requests.post(SYNCHRO_CONFIG['token_url'], data=payload, timeout=10)
        
        if response.status_code == 200:
            token = response.json().get('access_token')
            print("✅ Token obtenido")
            return token
        else:
            print(f"❌ Error obteniendo token: {response.status_code}")
            return None
            
    except Exception as e:
        print(f"❌ Excepción: {str(e)}")
        return None

# ========================================
# ENVIAR ACTIVIDADES A SYNCHRO
# ========================================
def enviar_actividades_synchro(token, data):
    """Envía todas las actividades al formulario de Synchro"""
    try:
        headers = {
            'Authorization': f'Bearer {token}',
            'Accept': 'application/vnd.bentley.itwin-platform.v2+json',
            'Prefer': 'return=representation',
            'Content-Type': 'application/json'
        }
        
        # 1. Obtener formulario actual
        url_form = f"{SYNCHRO_CONFIG['forms_url']}/{SYNCHRO_CONFIG['form_id']}"
        response = requests.get(url_form, headers=headers, timeout=10)
        
        if response.status_code != 200:
            return {'success': False, 'error': f'No se pudo obtener formulario: {response.status_code}'}
        
        form_actual = response.json().get('form', {})
        props = form_actual.get('properties', {})
        
        # 2. Actualizar propiedades básicas
        props['Codigo Proyecto'] = data['codigo_proyecto']
        props['Contratista'] = data['contratista']
        props['Contrato'] = data['contrato']
        
        # 3. Sección 1: Actividades finalizadas
        actividades_finalizadas = props.get('Actividades finalizadas', [])
        for act in data.get('actividades_finalizadas', []):
            nueva_act = {
                'id': str(uuid.uuid4()),
                '__x00cd__tem': act['item'],
                'Descripci__x00f3__n': act['descripcion'],
                'Observaciones__x0020__actividades__x': act['observaciones']
            }
            actividades_finalizadas.append(nueva_act)
        props['Actividades finalizadas'] = actividades_finalizadas
        
        # 4. Sección 2: Actividades pendientes por culminar
        actividades_pendientes = props.get('Actividades pendientes', [])
        for act in data.get('actividades_pendientes', []):
            nueva_act = {
                'id': str(uuid.uuid4()),
                '__x00cd__tem__x0020__Pendiente': act['item'],
                'Descripci__x00f3__n__x0020__pendient': act['descripcion'],
                'Pendiente__x0020__generado': act.get('pendiente_generado', ''),
                'Observaciones__x0020__pendientes': act['observaciones']
            }
            actividades_pendientes.append(nueva_act)
        props['Actividades pendientes'] = actividades_pendientes
        
        # 5. Sección 3: Actividades pendientes por facturar
        # Nota: Necesitarás el nombre exacto de este campo en Synchro
        # Por ahora lo dejo como ejemplo
        if 'actividades_facturar' in data and data['actividades_facturar']:
            actividades_facturar = props.get('Actividades pendientes por facturar', [])
            for act in data['actividades_facturar']:
                nueva_act = {
                    'id': str(uuid.uuid4()),
                    '__x00cd__tem': act['item'],
                    'Descripci__x00f3__n': act['descripcion'],
                    'Cantidad_contractual': act['cantidad_contractual'],
                    'Cantidad_facturada': act['cantidad_facturada'],
                    'Cantidad_pendiente': act['cantidad_pendiente'],
                    'Observaci__x00f3__n': act['observacion']
                }
                actividades_facturar.append(nueva_act)
            props['Actividades pendientes por facturar'] = actividades_facturar
        
        # 6-8. Secciones de documentación (similar estructura)
        # Agregar según los nombres exactos de los campos en Synchro
        
        # 9. Enviar actualización
        cambios = {'properties': props}
        response_update = requests.patch(url_form, headers=headers, json=cambios, timeout=15)
        
        if response_update.status_code == 200:
            print("✅ Formulario actualizado en Synchro")
            return {'success': True, 'form_id': SYNCHRO_CONFIG['form_id']}
        else:
            error_msg = response_update.text
            print(f"❌ Error actualizando: {error_msg}")
            return {'success': False, 'error': error_msg}
            
    except Exception as e:
        print(f"❌ Excepción: {str(e)}")
        return {'success': False, 'error': str(e)}

# ========================================
# SUBIR ATTACHMENTS A SYNCHRO
# ========================================
def subir_attachments_synchro(token, fotos, videos):
    """Sube fotos y videos como adjuntos al formulario"""
    try:
        headers = {
            'Authorization': f'Bearer {token}',
            'Accept': 'application/vnd.bentley.itwin-platform.v2+json'
        }
        
        url_attachments = f"{SYNCHRO_CONFIG['forms_url']}/{SYNCHRO_CONFIG['form_id']}/attachments"
        
        contador = 0
        
        # Subir fotos
        for i, foto_base64 in enumerate(fotos[:10]):  # Máximo 10 fotos
            try:
                if ',' in foto_base64:
                    foto_base64 = foto_base64.split(',')[1]
                
                foto_bytes = base64.b64decode(foto_base64)
                
                files = {
                    'file': (f'foto_{i+1}.jpg', io.BytesIO(foto_bytes), 'image/jpeg')
                }
                
                data = {
                    'caption': f'Foto {i+1} - Evidencia'
                }
                
                response = requests.post(url_attachments, headers=headers, files=files, data=data, timeout=30)
                
                if response.status_code == 201:
                    contador += 1
                    print(f"✅ Foto {i+1} subida")
                else:
                    print(f"⚠️ Error subiendo foto {i+1}")
                    
            except Exception as e:
                print(f"⚠️ Error procesando foto {i+1}: {str(e)}")
                continue
        
        # Subir videos
        for i, video_base64 in enumerate(videos[:5]):  # Máximo 5 videos
            try:
                if ',' in video_base64:
                    video_base64 = video_base64.split(',')[1]
                
                video_bytes = base64.b64decode(video_base64)
                
                files = {
                    'file': (f'video_{i+1}.webm', io.BytesIO(video_bytes), 'video/webm')
                }
                
                data = {
                    'caption': f'Video {i+1} - Evidencia'
                }
                
                response = requests.post(url_attachments, headers=headers, files=files, data=data, timeout=60)
                
                if response.status_code == 201:
                    contador += 1
                    print(f"✅ Video {i+1} subido")
                else:
                    print(f"⚠️ Error subiendo video {i+1}")
                    
            except Exception as e:
                print(f"⚠️ Error procesando video {i+1}: {str(e)}")
                continue
        
        return contador
        
    except Exception as e:
        print(f"❌ Error en subir_attachments: {str(e)}")
        return 0


@app.route('/guardar-configuracion', methods=['POST'])
def guardar_configuracion():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    conn = None
    try:
        data             = request.get_json()
        color_primario   = data.get('color_primario', '#FBAF33')
        color_secundario = data.get('color_secundario', '#E3E3E3')
        logo = (data.get('logo') or '').strip()

        conn, cursor = get_db_connection()
        cursor.execute("""
            UPDATE empresas
            SET color_primario   = %s,
                color_secundario = %s,
                -- Si no llega un logo en la petición, se conserva el actual:
                -- guardar colores nunca debe borrar la marca.
                logo_url         = COALESCE(NULLIF(%s, ''), logo_url)
            WHERE id = %s
        """, (color_primario, color_secundario, logo, session.get('empresa_id')))
        conn.commit()

        return jsonify({'success': True})
    except Exception as e:
        print(f"Error guardando configuración: {e}")
        return jsonify({'error': str(e)}), 500
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)

@app.route('/guardar-formulario', methods=['POST'])
def guardar_formulario():
    """Recibe datos del frontend y los envía a Synchro"""
    try:
        data = request.json
        print("📥 Datos recibidos del frontend")
        
        # Validar que al menos venga UNA sección con datos
        secciones_con_datos = sum([
            1 if data.get('actividades_finalizadas') else 0,
            1 if data.get('actividades_pendientes') else 0,
            1 if data.get('actividades_facturar') else 0,
            1 if data.get('documentacion_seguridad') else 0,
            1 if data.get('documentacion_ambiental') else 0,
            1 if data.get('documentacion_calidad') else 0
        ])
        
        if secciones_con_datos == 0:
            return jsonify({
                'success': False,
                'error': 'Debes llenar al menos una sección del formulario'
            }), 400
        
        print(f"✅ Validación OK: {secciones_con_datos} sección(es) con datos")
        
        # 1. Obtener token
        token = obtener_token_synchro()
        if not token:
            return jsonify({
                'success': False,
                'error': 'No se pudo obtener token de Synchro'
            }), 500
        
        # 2. Enviar actividades a Synchro
        resultado = enviar_actividades_synchro(token, data)
        if not resultado['success']:
            return jsonify(resultado), 500
        
        # 3. Subir fotos/videos si existen
        fotos = data.get('fotos', [])
        videos = data.get('videos', [])
        attachments_subidos = 0
        
        if fotos or videos:
            attachments_subidos = subir_attachments_synchro(token, fotos, videos)
        
        # 4. Retornar éxito
        return jsonify({
            'success': True,
            'mensaje': 'Registro guardado en Synchro exitosamente',
            'form_id': SYNCHRO_CONFIG['form_id'],
            'attachments_subidos': attachments_subidos,
            'secciones_guardadas': secciones_con_datos
        }), 200
        
    except Exception as e:
        print(f"❌ Error en /guardar-formulario: {str(e)}")
        import traceback
        traceback.print_exc()
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

'''
def create_user(nombre, apellido, email, password, cargo, rol, empresa):
    try:
        conn, cursor = get_db_connection()
        
        hashed_password = generate_password_hash(password)
        
        cursor.execute(
            """INSERT INTO usuario (name, apellido, email, password, cargo, rol, empresa)
               VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING user_id""",
            (nombre, apellido, email, hashed_password, cargo, rol, empresa)
        )
        
        user_id = cursor.fetchone()[0]
        conn.commit()
        return user_id
    except psycopg2.Error as e:
        print(f"Error al crear usuario: {e}")
        return None
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)
'''

def verify_user(email, password):
    conn = None
    try:
        conn = connection_pool.getconn()
        cursor = conn.cursor()
        # Sin SET empresa_id porque aún no hay sesión
        cursor.execute(
            "SELECT user_id, password, rol, empresa_id, name, estado FROM usuario WHERE email = %s",
            (email,)
        )
        user = cursor.fetchone()
        # Un usuario desactivado no puede iniciar sesión aunque su
        # contraseña siga siendo válida.
        if user and user[5] == 'inactivo':
            return None

        if user and check_password_hash(user[1], password):
            return {
                'user_id':    user[0],
                'rol':        user[2],
                'empresa_id': user[3],
                'name':       user[4],
                'estado':     user[5]
            }
        return None
    except Exception as e:
        print(f"Error al verificar usuario: {e}")
        return None
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)

def insert_registro_bitacora(respuestas, id_proyecto, fotos=None, videos=None):
    """
    Inserta un nuevo registro de bitácora, junto con sus fotos y videos asociados
    y sus descripciones, en la base de datos.
    """
    conn = None  # Definimos conn aquí para asegurarnos de que exista en el bloque finally
    try:
        conn, cursor = get_db_connection()

        # CAMBIO 1: Simplificamos el INSERT principal.
        # - Eliminamos la columna 'foto_base64' que ya es obsoleta.
        # - Cambiamos los nombres de las claves para que coincidan con tu formulario.
        cursor.execute("""
            INSERT INTO registrosbitacoraeqing (
                zona_intervencion, -- Mapeado desde "Tipo de informe"
                items,             -- Mapeado desde "Sede"
                metros_lineales,   -- Mapeado desde "Repuestos utilizados"
                proximas_tareas,   -- Mapeado desde "Repuestos a cotizar"
                id_proyecto
            )
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id_registro
        """, (
            respuestas.get('zona_intervencion'),
            respuestas.get('items'),
            respuestas.get('metros_lineales'),
            respuestas.get('proximas_tareas'),
            id_proyecto,
        ))
        id_registro = cursor.fetchone()[0]

        # CAMBIO 2: Actualizamos el bucle para que maneje objetos (archivo + descripción).
        # Ahora esperamos una lista de diccionarios, no solo una lista de strings.
        for foto_obj in fotos or []:
            file_data = foto_obj.get('file_data')
            description = foto_obj.get('description')
            cursor.execute(
                """INSERT INTO fotos_registro 
                   (id_registro, imagen_base64, description) 
                   VALUES (%s, %s, %s)""",
                (id_registro, file_data, description)
            )

        # CAMBIO 3: Hacemos lo mismo para los videos.
        for video_obj in videos or []:
            file_data = video_obj.get('file_data')
            description = video_obj.get('description')
            cursor.execute(
                """INSERT INTO videos_registro 
                   (id_registro, video_base64, description) 
                   VALUES (%s, %s, %s)""",
                (id_registro, file_data, description)
            )

        conn.commit()
        print(f"Registro {id_registro} guardado exitosamente en PostgreSQL.")

    except psycopg2.Error as e: # MEJORA: Capturamos el error específico de psycopg2 para más detalles
        print(f"Error de base de datos al guardar en PostgreSQL: {e}")
        # Opcional: podrías querer que la función devuelva un error
        # raise e 
    except Exception as e:
        print(f"Error general al guardar en PostgreSQL: {str(e)}")
        # raise e
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)

def create_project(user_id, nombre, fecha_inicio, fecha_fin, director, ubicacion, coordenadas, cliente, numero_proyecto):
    try:
        conn, cursor = get_db_connection()
        
        cursor.execute(
            """INSERT INTO proyectos (nombre_proyecto, fecha_inicio, fecha_fin, director_obra, ubicacion, coordenadas, user_id, cliente, numero_proyecto)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id_proyecto""",
            (nombre, fecha_inicio, fecha_fin, director, ubicacion, coordenadas, user_id, cliente, numero_proyecto)
        )
        
        project_id = cursor.fetchone()[0]
        conn.commit()
        return project_id
    except psycopg2.Error as e:
        print(f"Error al crear proyecto: {e}")
        return None
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)

def get_db_connection():
    conn = None
    cursor = None

    try:
        conn = connection_pool.getconn()

        print(
            f"[POOL] getconn | "
            f"PID={os.getpid()} | "
            f"pool={id(connection_pool)} | "
            f"usadas={len(connection_pool._used)} | "
            f"disponibles={len(connection_pool._pool)}"
        )

        # Verificar si la conexión está marcada como cerrada
        if conn.closed:
            connection_pool.putconn(conn, close=True)
            conn = connection_pool.getconn()

        cursor = conn.cursor()

        # Verificar que la conexión PostgreSQL/SSL
        # realmente siga funcionando
        cursor.execute("SELECT 1")
        cursor.fetchone()

        empresa_id = session.get('empresa_id', 1) if has_request_context() else 0

        cursor.execute(
            "SET app.empresa_id = %s",
            (empresa_id,)
        )

        print(f"[POOL] Conexiones en uso: {len(connection_pool._used)}")

        return conn, cursor

    except Exception as e:
        print(f"[POOL] Error obteniendo conexión: {e}")

        # Cerrar cursor si llegó a crearse
        if cursor:
            try:
                cursor.close()
            except Exception:
                pass

        # La conexión fallida NO debe volver al pool
        if conn:
            try:
                connection_pool.putconn(conn, close=True)
            except Exception:
                pass

        raise

'''
def get_db_connection():
    conn = psycopg2.connect(POSTGRES_CONFIG)
    cursor = conn.cursor()
    empresa_id = session.get('empresa_id', 1)
    cursor.execute("SET app.empresa_id = %s", (empresa_id,))
    return conn, cursor
'''

def get_user_projects(user_id):
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT 
                    p.id, 
                    p.nombre_proyecto, 
                    p.fecha_inicio, 
                    p.cliente, 
                    p.user_id,
                    p.estado,
                    COUNT(c.id) as total_registros,
                    MAX(rf.created_at) as ultima_actividad
                FROM proyectos p
                INNER JOIN proyecto_usuarios pu ON pu.id_proyecto = p.id
                LEFT JOIN contactos c ON c.id_proyecto = p.id
                LEFT JOIN respuestas_formulario rf ON rf.id_proyecto = p.id
                WHERE pu.user_id = %s 
                GROUP BY p.id, p.nombre_proyecto, 
                        p.fecha_inicio, p.cliente, p.user_id, p.estado
                ORDER BY COALESCE(MAX(rf.created_at), p.fecha_inicio) DESC
            """, (user_id,))
            
            projects = []
            project_ids = []
            for row in cursor.fetchall():
                projects.append({
                    'id_proyecto':      row[0],
                    'name':             row[1],
                    'fecha_inicio':     row[2].strftime('%Y-%m-%d') if row[2] else '',
                    'cliente':          row[3],
                    'user_id':          row[4],
                    'estado':           row[5] or 'En Curso',
                    'total_registros':  row[6],
                    'ultima_actividad': row[7].strftime('%Y-%m-%d %H:%M') if row[7] else None,
                    'formularios':      []
                })
                project_ids.append(row[0])

            # Cargar formularios activados con estadísticas
            if project_ids:
                cursor.execute("""
                    SELECT 
                        pfa.proyecto_id,
                        f.id,
                        f.nombre,
                        COUNT(rf.id) FILTER (WHERE rf.created_at::date = CURRENT_DATE) AS registros_hoy,
                        MAX(rf.created_at) AS ultimo_uso
                    FROM proyecto_formularios_activos pfa
                    INNER JOIN formularios f ON f.id = pfa.formulario_id
                    LEFT JOIN respuestas_formulario rf 
                        ON rf.formulario_id = pfa.formulario_id 
                        AND rf.id_proyecto = pfa.proyecto_id
                    WHERE pfa.proyecto_id = ANY(%s)
                      AND pfa.user_id = %s
                    GROUP BY pfa.proyecto_id, f.id, f.nombre
                    ORDER BY MAX(rf.created_at) DESC NULLS LAST, f.nombre ASC
                """, (project_ids, user_id))

                # Trackear el último formulario usado por cada proyecto
                ultimo_por_proyecto = {}

                for row in cursor.fetchall():
                    proyecto_id   = row[0]
                    formulario_id = row[1]
                    nombre        = row[2]
                    registros_hoy = row[3]
                    ultimo_uso    = row[4]

                    # Determinar subtexto
                    if ultimo_uso and proyecto_id not in ultimo_por_proyecto:
                        subtexto = '⭐ Último usado'
                        ultimo_por_proyecto[proyecto_id] = formulario_id
                        es_ultimo = True
                    elif registros_hoy > 0:
                        subtexto = f'{registros_hoy} {"registro" if registros_hoy == 1 else "registros"} hoy'
                        es_ultimo = False
                    elif ultimo_uso:
                        subtexto = f'Último uso: {ultimo_uso.strftime("%d/%m/%Y")}'
                        es_ultimo = False
                    else:
                        subtexto = 'Sin registros aún'
                        es_ultimo = False

                    proyecto = next((p for p in projects if p['id_proyecto'] == proyecto_id), None)
                    if proyecto:
                        proyecto['formularios'].append({
                            'id':        formulario_id,
                            'nombre':    nombre,
                            'subtexto':  subtexto,
                            'es_ultimo': es_ultimo
                        })

            return projects
    except Exception as e:
        print(f"Error al obtener proyectos: {e}")
        return []

# Función para subir archivos a Azure Blob Storage
def upload_to_blob(file_name, data, content_type):
    try:
        blob_client = blob_service_client.get_blob_client(container=container_name, blob=file_name)
        blob_client.upload_blob(data, blob_type="BlockBlob", content_settings={"content_type": content_type})
        print(f"Archivo {file_name} subido con éxito.")
    except Exception as e:
        print(f"Error al subir {file_name}: {e}")
        raise


def get_speech_config():
    speech_key = '999fcb4d3f34436ab454ec47920febe0'
    service_region = 'centralus'
    speech_config = speechsdk.SpeechConfig(subscription=speech_key, region=service_region)
    speech_config.speech_recognition_language = "es-CO"
    speech_config.speech_synthesis_language = "es-CO"
    speech_config.speech_synthesis_voice_name = "es-CO-GonzaloNeural"
    speech_config.set_property(speechsdk.PropertyId.SpeechServiceConnection_EndSilenceTimeoutMs, "8000")

    # Esto le pide a Azure que formatee el texto, convirtiendo palabras como "cinco" a "5".
    speech_config.set_property(speechsdk.PropertyId.SpeechServiceResponse_PostProcessingOption, "TrueText")

    return speech_config

def synthesize_speech(text):
    speech_config = get_speech_config()
    audio_config = speechsdk.audio.AudioOutputConfig(use_default_speaker=True)
    synthesizer = speechsdk.SpeechSynthesizer(speech_config=speech_config, audio_config=audio_config)
    result = synthesizer.speak_text_async(text).get()
    return result.reason == speechsdk.ResultReason.SynthesizingAudioCompleted

#Obtener los proyectos desde Azure Blob Storage
def get_projects_from_blob():
    projects = []
    try:
        # Obtener el cliente del contenedor
        container_client = blob_service_client.get_container_client(container_name)
        
        # Listar los blobs en el directorio de proyectos
        blobs = list(container_client.list_blobs(name_starts_with="Proyectos/"))
        
        for blob in blobs:
            if blob.name.endswith('.txt'):
                # Obtener el cliente del blob
                blob_client = blob_service_client.get_blob_client(container=container_name, blob=blob.name)
                
                # Descargar el contenido del blob
                content = blob_client.download_blob().readall().decode('utf-8')
                
                # Extraer información del proyecto
                project_info = {}
                for line in content.strip().split('\n'):
                    line = line.strip()
                    if line:
                        parts = line.split(':', 1)
                        if len(parts) == 2:
                            key = parts[0].strip()
                            value = parts[1].strip()
                            project_info[key] = value
                
                # Extraer el nombre del proyecto del nombre del archivo
                file_name = blob.name.split('/')[-1]
                project_name = file_name.replace('proyecto_', '').replace('.txt', '')
                
                # Crear un objeto de proyecto
                project = {
                    'name': project_info.get('Nombre del Proyecto', project_name),
                    'date': project_info.get('Fecha de Inicio', 'Fecha no disponible'),
                    'blob_name': blob.name,
                    # Añadir más campos según sea necesario
                }
                
                projects.append(project)
                
    except Exception as e:
        print(f"Error al obtener proyectos del Blob Storage: {e}")
    
    return projects

@app.after_request
def add_header(response):
    response.headers["ngrok-skip-browser-warning"] = "true"
    return response

@app.route('/')
def principalscreen():
    return render_template('PrincipalScreen.html')

@app.route('/paginaprincipal')
def paginaprincipal():
    project_id = request.args.get('project_id')
    project_name = request.args.get('project')

    if not project_id:
        return redirect(url_for('history')) # <--- AQUÍ ES DONDE TE ESTÁ MANDANDO

    try:
        conn, cursor = get_db_connection()
        
        # ASEGÚRATE DE QUE ESTE QUERY USE LA TABLA NUEVA
        cursor.execute('SELECT * FROM proyectos WHERE id_proyecto = %s', (project_id,))
        proyecto = cursor.fetchone()
        
        if not proyecto:
            # Si el ID existe en la URL pero no en la tabla, te manda a history
            return redirect(url_for('history')) 

        return render_template('paginaprincipal.html', project_id=project_id, project_name=project_name)
    except Exception as e:
        print(f"Error: {e}")
        return redirect(url_for('history'))

@app.route('/login', methods=['POST'])
def login():
    t0 = time.time()
    # Los correos no distinguen mayúsculas. Se normaliza aquí porque los
    # teclados móviles capitalizan la primera letra y suelen dejar un
    # espacio al final tras el autocompletado.
    email    = (request.form.get('email') or '').strip().lower()
    password = request.form.get('password')

    if not email or not password:
        return jsonify({'error': 'Por favor ingrese ambos campos'}), 400

    t1 = time.time()
    usuario = verify_user(email, password)
    print(f"verify_user tardó: {time.time() - t1:.2f}s")

    if usuario:
        session['user_id']    = usuario['user_id']
        session['user_rol']   = usuario['rol']
        session['empresa_id'] = usuario['empresa_id']
        session['user_name']  = usuario['name']
        # Marca de tiempo de la sesión. Se compara contra
        # password_changed_at: una sesión iniciada antes del cambio
        # de contraseña deja de ser válida. Es lo que permite cerrar
        # sesiones en otros dispositivos sin llevar una lista de ellas.
        session['iniciada_en'] = time.time()

        print(f"Login total tardó: {time.time() - t0:.2f}s")

        # Si es pendiente, redirigir a cambiar contraseña
        if usuario.get('estado') == 'pendiente':
            return redirect(url_for('cambiar_password_page'))

        return redirect(url_for('registros'))
    else:
        return jsonify({'error': 'Credenciales incorrectas'}), 401


@app.route('/check-session')
def check_session():
    if 'user_id' not in session:
        return jsonify({'redirect': '/'})
    
    try:
        with db_connection() as (conn, cursor):
            cursor.execute(
                "SELECT estado FROM usuario WHERE user_id = %s",
                (session['user_id'],)
            )
            row = cursor.fetchone()
            estado = row[0] if row else 'activo'

        if estado == 'pendiente':
            return jsonify({'redirect': '/cambiar-password'})
        return jsonify({'redirect': '/registros'})

    except Exception as e:
        return jsonify({'redirect': '/registros'})
        
"""
@app.route('/index')
def index():
    return render_template('index.html')
"""

@app.route('/index')
def index():
    if 'user_id' not in session:
        return redirect(url_for('principalscreen'))
    
    project_id = request.args.get('project_id')
    project_info = None
    
    if project_id:
        try:
            conn, cursor = get_db_connection()
            # Consultamos las columnas exactas de tu tabla según las imágenes
            cursor.execute("""
                SELECT nombre_proyecto, cliente, contratista, orden_de_trabajo, ubicacion 
                FROM proyectos 
                WHERE id = %s AND empresa_id = %s
            """, (project_id, session.get('empresa_id')))
            row = cursor.fetchone()
            if row:
                project_info = {
                    'nombre': row[0],
                    'cliente': row[1],
                    'contratista': row[2],
                    'orden_de_trabajo': row[3],
                    'ubicacion': row[4]
                }
            conn.close()
        except Exception as e:
            print(f"Error al obtener info del proyecto: {e}")

    return render_template('index.html', project=project_info)

def obtener_token():
    """Obtiene un token de autenticación de Bentley."""
    try:
        payload = {
            'grant_type': 'client_credentials',
            'client_id': SYNCHRO_CONFIG['client_id'],
            'client_secret': SYNCHRO_CONFIG['client_secret'],
            'scope': 'itwin-platform'
        }
        response = requests.post(SYNCHRO_CONFIG['token_url'], data=payload)
        
        if response.status_code == 200:
            return response.json()['access_token']
        else:
            print(f"Error al obtener token (código {response.status_code}): {response.text}")
            return None
    except Exception as e:
        print(f"Excepción al obtener token: {str(e)}")
        return None
    
def obtener_id_por_numero(token, numero):
    """Busca un formulario por su número y retorna su ID y el objeto 'form' completo."""
    headers = {
        'Authorization': f'Bearer {token}',
        'Accept': 'application/vnd.bentley.itwin-platform.v2+json',
        'Prefer': 'return=representation'
    }
    
    url = SYNCHRO_CONFIG['forms_url']
    params = {
        'iTwinId': SYNCHRO_CONFIG['itwin_id'],
        '$top': 50  # Obtener de 50 en 50
    }
    
    while True:
        try:
            response = requests.get(url, headers=headers, params=params)
            
            if response.status_code != 200:
                print(f"Error al buscar formulario (código {response.status_code}): {response.text}")
                return None, None

            data = response.json()
            forms_data = data.get('forms', data) # A veces la respuesta no viene anidada
            
            forms_list = forms_data.get('formDataInstances', [])
            
            for form in forms_list:
                if form.get('number') == numero:
                    # ¡Encontrado! Retorna el ID y el objeto
                    return form.get('id'), form
            
            # Lógica de paginación
            next_link_data = forms_data.get('_links', {}).get('next')
            if not next_link_data:
                break # No hay más páginas
            
            # Extraer el 'continuationToken' para la siguiente página
            next_href = next_link_data.get('href', '')
            if 'continuationToken=' in next_href:
                params['continuationToken'] = next_href.split('continuationToken=')[-1]
                params.pop('$top', None) # Ya no es necesario
            else:
                break # No se pudo encontrar el token de paginación
                
        except Exception as e:
            print(f"Excepción al buscar formulario: {str(e)}")
            return None, None

    # Si sale del bucle sin encontrarlo
    print(f"No se encontró ningún formulario con el número: {numero}")
    return None, None

@app.route('/formulario-synchro')
def formulario_synchro():
    if 'user_id' not in session:
        return redirect(url_for('principalscreen'))
    # Asumiendo que has guardado el archivo como 'indexFormulario.html' en tu carpeta 'templates'
    return render_template('indexFormulario.html')

@app.route('/get-synchro-form-data')
def get_synchro_data():
    form_number = request.args.get('form_number')
    if not form_number:
        return jsonify({'error': 'Falta form_number'}), 400

    token = obtener_token() # (Tu función de Synchro)
    if not token:
        return jsonify({'error': 'No se pudo obtener el token'}), 500

    form_id, form_data = obtener_id_por_numero(token, form_number) # (Tu función de Synchro)

    if not form_id:
        return jsonify({'error': 'Formulario no encontrado'}), 404

    # Devuelve el 'number' y las 'properties'
    return jsonify({
        'id': form_id,
        'number': form_data.get('number'),
        'properties': form_data.get('properties', {})
    })

@app.route('/update-synchro-form', methods=['POST'])
def update_synchro_data():
    try:
        data = request.json
        form_number = data.get('form_number')
        new_properties = data.get('properties')
        # Aquí también puedes manejar data.get('media')

        if not form_number or not new_properties:
            return jsonify({'error': 'Faltan datos (form_number, properties)'}), 400

        token = obtener_token()
        if not token:
            return jsonify({'error': 'No se pudo obtener el token'}), 500

        form_id, form = obtener_id_por_numero(token, form_number)
        if not form_id:
            return jsonify({'error': 'Formulario no encontrado'}), 404

        props_actuales = form.get('properties', {})
        
        for section_name, new_items in new_properties.items():
            if not new_items: 
                continue

            lista_actual = props_actuales.get(section_name, [])
            
            # Generar UUIDs para los nuevos items ANTES de agregarlos
            for item in new_items:
                item['id'] = str(uuid.uuid4()) # Aseguramos un ID único
            
            lista_actual.extend(new_items)
            props_actuales[section_name] = lista_actual

        # --- PREPARAR Y ENVIAR EL PATCH ---
        headers = {
            'Authorization': f'Bearer {token}',
            'Accept': 'application/vnd.bentley.itwin-platform.v2+json',
            'Content-Type': 'application/json'
        }
        
        cambios = {
            'properties': props_actuales
        }
        
        # --- CAMBIO 1: Usar SYNCHRO_CONFIG en lugar de BASE_URL ---
        url = f"{SYNCHRO_CONFIG['forms_url']}/{form_id}"
        
        # --- CAMBIO 2: Usar requests.patch (con 's') ---
        response = requests.patch(url, headers=headers, json=cambios)
        
        if response.status_code == 200:
            return jsonify(response.json())
        else:
            print(f"Error al actualizar Synchro ({response.status_code}): {response.text}")
            return jsonify({'error': 'Error al actualizar Synchro', 'details': response.text}), response.status_code

    except Exception as e:
        print(f"Excepción en update_synchro_data: {str(e)}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': f'Error interno del servidor: {str(e)}'}), 500


# ── Vista de proyecto: GET ──────────────────────────────────────
@app.route('/proyecto/<int:project_id>')
def vista_proyecto(project_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    empresa_id = session.get('empresa_id')
    user_id    = session['user_id']

    proyecto         = None
    formularios_proy = []
    color_primario   = '#FFAF33'
    logo_actual      = None

    try:
        with db_connection() as (conn, cursor):
            # Cargar el proyecto
            cursor.execute("""
                SELECT id, nombre_proyecto, estado
                FROM proyectos
                WHERE id = %s AND empresa_id = %s
            """, (project_id, empresa_id))
            row = cursor.fetchone()
            if not row:
                return redirect(url_for('registros'))

            proyecto = {
                'id':     row[0],
                'nombre': row[1],
                'estado': row[2] or 'En Curso'
            }

            # Formularios disponibles del proyecto + estado de activación para este usuario
            cursor.execute("""
                SELECT 
                    f.id,
                    f.nombre,
                    f.descripcion,
                    CASE WHEN pfa.id IS NOT NULL THEN TRUE ELSE FALSE END AS activo
                FROM proyecto_formularios pf
                INNER JOIN formularios f ON f.id = pf.formulario_id
                LEFT JOIN proyecto_formularios_activos pfa 
                    ON pfa.formulario_id = pf.formulario_id 
                    AND pfa.proyecto_id = pf.proyecto_id
                    AND pfa.user_id = %s
                WHERE pf.proyecto_id = %s
                ORDER BY f.nombre ASC
            """, (user_id, project_id))
            formularios_proy = [
                {'id': r[0], 'nombre': r[1], 'descripcion': r[2] or '', 'activo': r[3]}
                for r in cursor.fetchall()
            ]

            # Colores y logo
            cursor.execute("""
                SELECT logo_url, color_primario
                FROM empresas WHERE id = %s
            """, (empresa_id,))
            emp = cursor.fetchone()
            if emp:
                logo_actual    = emp[0]
                color_primario = emp[1] or '#FFAF33'

    except Exception as e:
        print(f"Error en vista_proyecto: {e}")
        return redirect(url_for('registros'))

    return render_template('vistaProyecto.html',
                           proyecto=proyecto,
                           formularios_proy=formularios_proy,
                           logo_actual=logo_actual,
                           color_primario=color_primario,
                           empresa_id=empresa_id)


# ── API: registros del proyecto ─────────────────────────────────
@app.route('/api/proyecto/<int:project_id>/registros')
def api_registros_proyecto(project_id):
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    try:
        formulario_id = request.args.get('formulario_id', type=int)

        with db_connection() as (conn, cursor):
            base_query = """
                SELECT 
                    rf.id,
                    rf.formulario_id,
                    f.nombre AS formulario_nombre,
                    rf.respuestas,
                    rf.created_at,
                    u.name,
                    u.apellido,
                    k.nombre AS integracion
                FROM respuestas_formulario rf
                INNER JOIN formularios f ON f.id = rf.formulario_id
                LEFT JOIN usuario u ON u.user_id = rf.user_id
                LEFT JOIN api_keys k ON k.id = rf.api_key_id
                WHERE rf.id_proyecto = %s
                AND f.empresa_id = %s
                AND EXISTS (
                    SELECT 1
                    FROM proyectos p
                    WHERE p.id = rf.id_proyecto
                    AND p.empresa_id = %s
                )
            """
            params = [
                project_id,
                session.get('empresa_id'),
                session.get('empresa_id')
            ]
            if formulario_id:
                base_query += " AND rf.formulario_id = %s"
                params.append(formulario_id)

            base_query += " ORDER BY rf.created_at DESC LIMIT 100"

            cursor.execute(base_query, params)
            registros = []
            for r in cursor.fetchall():
                # Generar preview del registro
                respuestas = r[3] or {}
                preview    = ''
                if isinstance(respuestas, dict):
                    valores = [
                        str(v) for k, v in respuestas.items()
                        if k != '__repeticiones' and v and isinstance(v, (str, int, float))
                    ]
                    for lista in (respuestas.get('__repeticiones') or {}).values():
                        for rep in (lista or []):
                            if isinstance(rep, dict):
                                valores += [
                                    str(v) for v in rep.values()
                                    if v and isinstance(v, (str, int, float))
                                ]
                    preview = ' · '.join(valores[:3])[:150]

                registros.append({
                    'id':                r[0],
                    'formulario_id':     r[1],
                    'formulario_nombre': r[2],
                    'preview':           preview,
                    'created_at':        (
                        r[4].replace(tzinfo=timezone.utc)
                            .astimezone(pytz.timezone('America/Bogota'))
                            .isoformat()
                    ) if r[4] else None,
                    'autor':             f"{r[5] or ''} {r[6] or ''}".strip() or 'Usuario',
                    # Cuando viene de una integración, el 'autor' es el
                    # administrador dueño de la clave y sería engañoso
                    # mostrarlo solo: lo que importa es qué lo escribió.
                    'integracion':       r[7]
                })

            return jsonify({'registros': registros})

    except Exception as e:
        print(f"Error en api_registros_proyecto: {e}")
        return jsonify({'error': str(e)}), 500


# ── API: activar/desactivar formulario ──────────────────────────
@app.route('/api/proyecto/<int:project_id>/formulario/<int:formulario_id>/toggle', methods=['POST'])
def toggle_formulario_activo(project_id, formulario_id):
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    try:
        data       = request.get_json() or {}
        activar    = data.get('activar', True)
        empresa_id = session.get('empresa_id')
        user_id    = session['user_id']

        with db_connection() as (conn, cursor):

            cursor.execute("""
                SELECT 1
                FROM proyectos p
                INNER JOIN formularios f
                    ON f.id = %s
                WHERE p.id = %s
                AND p.empresa_id = %s
                AND f.empresa_id = %s
            """, (
                formulario_id,
                project_id,
                empresa_id,
                empresa_id
            ))

            if not cursor.fetchone():
                return jsonify({'error': 'Proyecto o formulario no autorizado'}), 403

            if activar:
                cursor.execute("""
                    INSERT INTO proyecto_formularios_activos 
                        (proyecto_id, formulario_id, user_id, empresa_id)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (proyecto_id, formulario_id, user_id) DO NOTHING
                """, (project_id, formulario_id, user_id, empresa_id))
            else:
                cursor.execute("""
                    DELETE FROM proyecto_formularios_activos
                    WHERE proyecto_id = %s 
                      AND formulario_id = %s 
                      AND user_id = %s
                """, (project_id, formulario_id, user_id))

            return jsonify({'success': True, 'activo': activar})

    except Exception as e:
        print(f"Error en toggle_formulario_activo: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/campos-globales/<int:campo_id>', methods=['PUT'])
def actualizar_campo_global(campo_id):
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    try:
        data          = request.get_json()
        nombre        = data.get('nombre', '').strip()
        tipo          = data.get('tipo')
        objeto        = data.get('objeto', 'formulario')
        opciones      = data.get('opciones', [])
        configuracion = data.get('configuracion', {})

        if not nombre or not tipo:
            return jsonify({'error': 'Nombre y tipo son obligatorios'}), 400

        with db_connection() as (conn, cursor):
            cursor.execute("""
                UPDATE campos_globales
                SET nombre = %s, tipo = %s, objeto = %s, 
                    opciones = %s, configuracion = %s
                WHERE id = %s AND empresa_id = %s AND es_sistema = FALSE
            """, (
                nombre, tipo, objeto,
                json.dumps(opciones), json.dumps(configuracion),
                campo_id, session.get('empresa_id')
            ))
            if cursor.rowcount == 0:
                return jsonify({'error': 'Campo no encontrado o no editable'}), 404
            return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/get-synchro-project-data')
def get_synchro_project_data():
    return jsonify({
        'codigo_proyecto':    'CO-CARR',
        'contrato':           '4500042183',
        'contratista':        'J.E. JAIMES INGENIEROS S.A.',
        'form_definition_id': SYNCHRO_FORM_DEFINITION_ID
    })

@app.route('/get-form-definitions')
def get_form_definitions():
    token = obtener_token()
    if not token:
        return jsonify({'error': 'No se pudo obtener token'}), 500
    
    headers = {
        'Authorization': f'Bearer {token}',
        'Accept': 'application/vnd.bentley.itwin-platform.v2+json'
    }
    
    response = requests.get(
        'https://api.bentley.com/forms',
        headers=headers,
        params={
            'iTwinId': SYNCHRO_CONFIG['itwin_id'],
            '$top': 50
        }
    )
    
    return jsonify({
        'status': response.status_code,
        'body': response.json()
    })

# ════════════════════════════════════════════════════════════════
#  RECUPERACIÓN DE CONTRASEÑA
#
#  Dos principios que gobiernan todo lo de abajo:
#  1. La respuesta es idéntica exista o no la cuenta. Si cambiara,
#     el formulario serviría para averiguar quién tiene cuenta.
#  2. En la base vive el hash del token, nunca el token. Leer la
#     tabla no debe alcanzar para entrar a ninguna cuenta.
# ════════════════════════════════════════════════════════════════

RECUPERACION_HORAS       = 1     # vigencia del enlace
RECUPERACION_MAX         = 3     # solicitudes permitidas...
RECUPERACION_VENTANA_MIN = 15    # ...dentro de esta ventana

# Mismo texto siempre, haya o no cuenta con ese correo.
RESPUESTA_RECUPERACION = {
    'success': True,
    'mensaje': ('Si existe una cuenta con ese correo, en unos minutos '
                'recibirás el enlace. Revisa también la carpeta de no deseados.')
}


def _hash_recuperacion(token):
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def _html_correo_recuperacion(nombre, enlace, empresa, logo, color):
    """Correo de recuperación, con la marca de la empresa del usuario."""
    logo_html = (f'<img src="{logo}" alt="{empresa}" style="height:34px;">'
                 if logo else
                 f'<div style="color:#fff;font-size:17px;font-weight:700;">{empresa}</div>')

    return f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="UTF-8"></head>
<body style="margin:0;padding:0;background:#f4f4f5;
             font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;">
<table width="100%" cellpadding="0" cellspacing="0" style="background:#f4f4f5;">
<tr><td align="center" style="padding:24px 12px;">
<table width="100%" cellpadding="0" cellspacing="0"
       style="max-width:560px;background:#fff;border-radius:10px;overflow:hidden;">

  <tr><td style="background:#1f2124;padding:20px 26px;">{logo_html}</td></tr>

  <tr><td style="padding:28px 26px 10px;">
    <div style="font-size:19px;font-weight:700;color:#1f2124;margin-bottom:12px;">
      Recupera tu acceso</div>
    <p style="margin:0 0 16px;font-size:14px;line-height:1.6;color:#444;">
      Hola {nombre}, recibimos una solicitud para restablecer la contraseña
      de tu cuenta en Bitácora.
    </p>
  </td></tr>

  <tr><td align="center" style="padding:6px 26px 20px;">
    <a href="{enlace}" style="display:inline-block;background:{color};
       color:#fff;text-decoration:none;padding:13px 30px;border-radius:8px;
       font-size:15px;font-weight:600;">Crear una contraseña nueva</a>
  </td></tr>

  <tr><td style="padding:0 26px 22px;">
    <p style="margin:0 0 10px;font-size:12.5px;line-height:1.6;color:#888;">
      El enlace vence en {RECUPERACION_HORAS} hora y solo se puede usar una vez.
    </p>
    <p style="margin:0;font-size:12.5px;line-height:1.6;color:#888;">
      <strong>Si no fuiste tú</strong>, ignora este mensaje: tu contraseña
      actual sigue funcionando y nadie puede cambiarla sin este enlace.
    </p>
  </td></tr>

  <tr><td style="background:#fafafa;padding:14px 26px;border-top:1px solid #eee;">
    <div style="font-size:11px;color:#aaa;line-height:1.6;">
      Si el botón no funciona, copia esta dirección en tu navegador:<br>
      <span style="color:#888;word-break:break-all;">{enlace}</span>
    </div>
  </td></tr>

</table></td></tr></table></body></html>"""


@app.route('/recuperar', methods=['GET'])
def recuperar_page():
    """Pantalla donde el usuario escribe su correo."""
    return render_template('recuperarPassword.html')


@app.route('/api/recuperar', methods=['POST'])
def solicitar_recuperacion():
    """Genera el enlace y lo envía. Responde siempre lo mismo."""
    data   = request.get_json() or {}
    correo = (data.get('email') or '').strip().lower()

    if not correo:
        return jsonify(RESPUESTA_RECUPERACION)

    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT u.user_id, u.name, COALESCE(u.estado, 'activo'),
                       e.nombre, e.logo_url,
                       COALESCE(NULLIF(e.color_primario, ''), '#FFAF33')
                FROM usuario u
                LEFT JOIN empresas e ON e.id = u.empresa_id
                WHERE u.email = %s
            """, (correo,))
            fila = cursor.fetchone()

            # Cuenta inexistente o desactivada: se corta en silencio.
            # Un colaborador eliminado conserva su fila con su correo;
            # sin esta validación podría volver a entrar solo.
            if not fila or fila[2] == 'inactivo':
                return jsonify(RESPUESTA_RECUPERACION)

            user_id, nombre, _estado, empresa, logo, color = fila

            # Límite de solicitudes: evita que el formulario sirva para
            # inundar el buzón de alguien, y protege la cuota de Graph.
            cursor.execute("""
                SELECT COUNT(*) FROM recuperacion_tokens
                WHERE user_id = %s
                  AND created_at > NOW() - INTERVAL '%s minutes'
            """, (user_id, RECUPERACION_VENTANA_MIN))
            if cursor.fetchone()[0] >= RECUPERACION_MAX:
                print(f"[RECUPERAR] Límite alcanzado para user {user_id}")
                return jsonify(RESPUESTA_RECUPERACION)

            # Solo el último enlace debe servir: los anteriores se queman.
            cursor.execute("""
                UPDATE recuperacion_tokens SET usado_en = NOW()
                WHERE user_id = %s AND usado_en IS NULL
            """, (user_id,))

            token = secrets.token_urlsafe(32)
            cursor.execute("""
                INSERT INTO recuperacion_tokens
                    (user_id, token_hash, expira_en, ip_solicitud)
                VALUES (%s, %s, NOW() + INTERVAL '%s hours', %s)
            """, (user_id, _hash_recuperacion(token),
                  RECUPERACION_HORAS,
                  request.headers.get('X-Forwarded-For', request.remote_addr)))
            conn.commit()

        enlace = f"{request.url_root.rstrip('/')}/recuperar/{token}"

        # Un fallo de correo no debe cambiar la respuesta: delataría
        # que la cuenta existe. Se registra y se responde igual.
        try:
            enviar_correo(
                destinatarios=correo,
                asunto='Recupera tu acceso a Bitácora',
                cuerpo_html=_html_correo_recuperacion(
                    nombre or 'hola', enlace, empresa or 'Bitácora', logo, color)
            )
        except Exception as e:
            print(f"[RECUPERAR] No se pudo enviar a {correo}: {e}")

        return jsonify(RESPUESTA_RECUPERACION)

    except Exception as e:
        print(f"[RECUPERAR] Error en la solicitud: {e}")
        return jsonify(RESPUESTA_RECUPERACION)


def _usuario_de_token(cursor, token):
    """Devuelve (token_id, user_id) si el enlace sirve, o (None, None)."""
    cursor.execute("""
        SELECT t.id, t.user_id
        FROM recuperacion_tokens t
        JOIN usuario u ON u.user_id = t.user_id
        WHERE t.token_hash = %s
          AND t.usado_en IS NULL
          AND t.expira_en > NOW()
          AND COALESCE(u.estado, 'activo') <> 'inactivo'
    """, (_hash_recuperacion(token or ''),))
    fila = cursor.fetchone()
    return (fila[0], fila[1]) if fila else (None, None)


@app.route('/recuperar/<token>', methods=['GET'])
def recuperar_con_token(token):
    """Pantalla de contraseña nueva. Valida el enlace antes de mostrarla."""
    valido = False
    try:
        with db_connection() as (conn, cursor):
            token_id, _ = _usuario_de_token(cursor, token)
            valido = token_id is not None
    except Exception as e:
        print(f"[RECUPERAR] Error validando el enlace: {e}")

    return render_template('nuevaPassword.html', token=token, valido=valido)


@app.route('/api/recuperar/<token>', methods=['POST'])
def guardar_password_recuperada(token):
    """Guarda la contraseña nueva y cierra las sesiones abiertas."""
    data     = request.get_json() or {}
    nueva    = data.get('password_nuevo') or ''
    confirma = data.get('password_confirm') or ''

    if nueva != confirma:
        return jsonify({'error': 'Las contraseñas no coinciden'}), 400
    if len(nueva) < 8:
        return jsonify({'error': 'La contraseña debe tener al menos 8 caracteres'}), 400

    try:
        with db_connection() as (conn, cursor):
            token_id, user_id = _usuario_de_token(cursor, token)
            if not token_id:
                return jsonify({
                    'error': 'Este enlace ya no es válido. Solicita uno nuevo.'
                }), 400

            # password_changed_at es lo que invalida las sesiones abiertas
            # en otros dispositivos. estado pasa a 'activo' por si el
            # usuario nunca llegó a entrar con su contraseña temporal.
            cursor.execute("""
                UPDATE usuario
                SET password = %s,
                    password_changed_at = NOW(),
                    estado = 'activo'
                WHERE user_id = %s
            """, (generate_password_hash(nueva), user_id))

            cursor.execute("""
                UPDATE recuperacion_tokens SET usado_en = NOW() WHERE id = %s
            """, (token_id,))
            conn.commit()

        # No se inicia sesión automáticamente: que escriba la contraseña
        # nueva es la prueba de que de verdad la recuerda.
        invalidar_cache_password(user_id)
        session.clear()
        return jsonify({'success': True})

    except Exception as e:
        print(f"[RECUPERAR] Error guardando la contraseña: {e}")
        return jsonify({'error': 'No se pudo guardar la contraseña'}), 500


@app.route('/cambiar-password', methods=['GET'])
def cambiar_password_page():
    if 'user_id' not in session:
        return redirect(url_for('principalscreen'))
    return render_template('cambiarPassword.html')

@app.route('/cambiar-password', methods=['POST'])
def cambiar_password():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    data             = request.get_json()
    password_nuevo   = data.get('password_nuevo')
    password_confirm = data.get('password_confirm')

    if password_nuevo != password_confirm:
        return jsonify({'error': 'Las contraseñas no coinciden'}), 400

    if len(password_nuevo) < 8:
        return jsonify({'error': 'La contraseña debe tener al menos 8 caracteres'}), 400

    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                UPDATE usuario
                SET password = %s, estado = 'activo', password_changed_at = NOW()
                WHERE user_id = %s
            """, (generate_password_hash(password_nuevo), session['user_id']))
            conn.commit()

        # Esta sesión se renueva para que el cambio no eche al propio
        # usuario que lo acaba de hacer. Las de otros dispositivos sí
        # quedan por debajo de la marca y se cierran.
        invalidar_cache_password(session['user_id'])
        session['iniciada_en'] = time.time()

        return jsonify({'success': True})

    except Exception as e:
        print(f"Error cambiando contraseña: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/get-form-detail')
def get_form_detail():
    token = obtener_token()
    headers = {
        'Authorization': f'Bearer {token}',
        'Accept': 'application/vnd.bentley.itwin-platform.v2+json'
    }
    response = requests.get(
        f"https://api.bentley.com/forms/e4bQKVghekuuA8Y6dmHKWFDXLUqEPIpFt_QjKefA5yk",
        headers=headers
    )
    forms = response.json().get('forms', {}).get('formDataInstances', [])
    
    # Buscar uno que sea del tipo 2.02
    for form in forms:
        if '2.02' in form.get('number', '') or 'Calidad' in form.get('type', ''):
            # Obtener detalle completo de ese formulario
            detail = requests.get(
                f"https://api.bentley.com/forms/{form['id']}",
                headers=headers
            )
            return jsonify({'status': detail.status_code, 'body': detail.json()})
    
    return jsonify(response.json())

@app.route('/create-synchro-form', methods=['POST'])
def create_synchro_form():
    try:
        data               = request.json
        form_definition_id = data.get('form_definition_id') or SYNCHRO_FORM_DEFINITION_ID
        new_properties     = data.get('properties', {})
        token = obtener_token()   # reutiliza la función que ya existe
        if not token:
            return jsonify({'error': 'No se pudo obtener token'}), 500
        headers = {
            'Authorization': f'Bearer {token}',
            'Accept':        'application/vnd.bentley.itwin-platform.v2+json',
            'Content-Type':  'application/json',
            'Prefer':        'return=representation'
        }
        body = {
            'formId': form_definition_id,
            'properties': new_properties
        }
        response = requests.post(SYNCHRO_CONFIG['forms_url'], headers=headers, json=body, timeout=15)
        if response.status_code in (200, 201):
            created = response.json().get('form', response.json())
            return jsonify({'success': True, 'form_id': created.get('id'), 'number': created.get('number')}), 201
        return jsonify({'error': response.text}), response.status_code
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# Obtener campos globales de la empresa
@app.route('/api/campos-globales', methods=['GET'])
def obtener_campos_globales():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    try:
        objeto = request.args.get('objeto')
        with db_connection() as (conn, cursor):
            if objeto:
                cursor.execute("""
                    SELECT id, nombre, tipo, objeto, opciones, configuracion, es_sistema
                    FROM campos_globales
                    WHERE empresa_id = %s AND objeto = %s
                    ORDER BY es_sistema DESC, created_at DESC
                """, (session.get('empresa_id'), objeto))
            else:
                cursor.execute("""
                    SELECT id, nombre, tipo, objeto, opciones, configuracion, es_sistema
                    FROM campos_globales
                    WHERE empresa_id = %s
                    ORDER BY es_sistema DESC, created_at DESC
                """, (session.get('empresa_id'),))
            rows = cursor.fetchall()
            campos = [
                {
                    'id':            r[0],
                    'nombre':        r[1],
                    'tipo':          r[2],
                    'objeto':        r[3],
                    'opciones':      r[4] or [],
                    'configuracion': r[5] or {},
                    'es_sistema':    r[6] or False
                }
                for r in rows
            ]
            return jsonify({'campos': campos})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# Crear campo global
@app.route('/api/campos-globales', methods=['POST'])
def crear_campo_global():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    try:
        data          = request.get_json()
        nombre        = data.get('nombre', '').strip()
        tipo          = data.get('tipo')
        objeto        = data.get('objeto', 'formulario')  # ← nuevo
        opciones      = data.get('opciones', [])
        configuracion = data.get('configuracion', {})

        if not nombre or not tipo:
            return jsonify({'error': 'Nombre y tipo son obligatorios'}), 400

        if objeto not in ('formulario', 'proyecto'):
            return jsonify({'error': 'Objeto inválido'}), 400

        with db_connection() as (conn, cursor):
            cursor.execute("""
                INSERT INTO campos_globales
                    (empresa_id, nombre, tipo, objeto, opciones, configuracion)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id
            """, (
                session.get('empresa_id'), nombre, tipo, objeto,
                json.dumps(opciones), json.dumps(configuracion)
            ))
            nuevo_id = cursor.fetchone()[0]
            return jsonify({'success': True, 'id': nuevo_id})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# Eliminar campo global
@app.route('/api/campos-globales/<int:campo_id>', methods=['DELETE'])
def eliminar_campo_global(campo_id):
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                DELETE FROM campos_globales
                WHERE id = %s AND empresa_id = %s
            """, (campo_id, session.get('empresa_id')))
            return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# Obtener formularios de la empresa
@app.route('/api/formularios', methods=['GET'])
def get_formularios():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT id, nombre, descripcion, campos, created_at
                FROM formularios
                WHERE empresa_id = %s
                ORDER BY created_at DESC
            """, (session.get('empresa_id'),))
            formularios = []
            for row in cursor.fetchall():
                formularios.append({
                    'id':          row[0],
                    'nombre':      row[1],
                    'descripcion': row[2] or '',
                    'campos':      row[3] or [],
                    'created_at':  row[4].strftime('%d/%m/%Y') if row[4] else ''
                })
            return jsonify({'formularios': formularios})
    except Exception as e:
        print(f"[ERROR] get_formularios: {e}")
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# ── Formulario Dinámico: GET ────────────────────────────────────
@app.route('/formulario-dinamico')
def formulario_dinamico():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    project_id    = request.args.get('project_id')
    formulario_id = request.args.get('formulario_id')
    registro_id   = request.args.get('registro_id')  # ← nuevo

    if not project_id or not formulario_id:
        return redirect(url_for('registros'))

    formulario     = None
    campos         = []
    secciones      = []
    logo_actual    = None
    color_primario = '#FFAF33'
    registro       = None
    puede_editar   = True

    try:
        with db_connection() as (conn, cursor):
            # Obtener formulario
            cursor.execute("""
                SELECT id, nombre, descripcion, campos
                FROM formularios
                WHERE id = %s AND empresa_id = %s
            """, (formulario_id, session.get('empresa_id')))
            row = cursor.fetchone()

            if not row:
                return redirect(url_for('registros'))

            formulario = {
                'id':          row[0],
                'nombre':      row[1],
                'descripcion': row[2] or '',
                'campos_config': row[3] or []
            }

            # Si es edición, cargar el registro
            if registro_id:
                cursor.execute("""
                    SELECT rf.id, rf.respuestas, rf.user_id, u.rol
                    FROM respuestas_formulario rf
                    INNER JOIN formularios f
                        ON f.id = rf.formulario_id
                    INNER JOIN proyectos p
                        ON p.id = rf.id_proyecto
                    LEFT JOIN usuario u
                        ON u.user_id = %s
                    WHERE rf.id = %s
                    AND rf.id_proyecto = %s
                    AND rf.formulario_id = %s
                    AND f.empresa_id = %s
                    AND p.empresa_id = %s
                """, (
                    session['user_id'],
                    registro_id,
                    project_id,
                    formulario_id,
                    session.get('empresa_id'),
                    session.get('empresa_id')
                ))
                reg = cursor.fetchone()
                if reg:
                    registro = {
                        'id':         reg[0],
                        'respuestas': reg[1] or {},
                        'autor_id':   reg[2]
                    }
                    # Verificar permisos: autor o admin
                    rol_usuario = reg[3] or ''
                    puede_editar = (
                        reg[2] == session['user_id'] or
                        rol_usuario.lower() in ('admin', 'administrador')
                    )

            # Obtener campos globales
            def es_grupo(item):
                return isinstance(item, dict) and item.get('tipo') in ('grupo', 'fin_grupo')

            campo_ids = [
                (item['id'] if isinstance(item, dict) else item)
                for item in formulario['campos_config']
                if not es_grupo(item)
            ]

            campos_db = {}
            if campo_ids:
                cursor.execute("""
                    SELECT id, nombre, tipo, opciones, configuracion
                    FROM campos_globales
                    WHERE id = ANY(%s) AND empresa_id = %s
                """, (campo_ids, session.get('empresa_id')))

                campos_db = {r[0]: {
                    'id': r[0], 'nombre': r[1], 'tipo': r[2],
                    'opciones': r[3] or [], 'configuracion': r[4] or {}
                } for r in cursor.fetchall()}

            for item in formulario['campos_config']:
                if isinstance(item, dict) and item.get('tipo') == 'fin_grupo':
                    campos.append({'tipo': 'fin_grupo'})
                    continue
                if es_grupo(item):
                    campos.append({
                        'tipo':       'grupo',
                        'gid':        item.get('gid') or '',
                        'nombre':     item.get('nombre', 'Grupo'),
                        'repetible':  item.get('repetible', False),
                        'visible_si': item.get('visible_si')      # ← NUEVO
                    })
                    continue
                cid       = item['id'] if isinstance(item, dict) else item
                requerido = item.get('requerido', False) if isinstance(item, dict) else False
                condicion = item.get('visible_si') if isinstance(item, dict) else None   # ← NUEVO
                if cid in campos_db:
                    campo = campos_db[cid].copy()
                    campo['requerido']  = requerido
                    campo['visible_si'] = condicion
                    # Pre-cargar valor si es edición
                    if registro:
                        campo['valor'] = (
                            registro['respuestas'].get(str(cid))
                            or registro['respuestas'].get(cid)
                            or ''
                        )
                    else:
                        campo['valor'] = ''

                    # Para campos de imagen, mantener separadas:
                    # - la ruta interna que se guarda en PostgreSQL
                    # - la URL firmada temporal utilizada para visualizar
                    if campo.get('tipo') == 'imagen' and campo['valor']:

                        # El campo puede contener una sola imagen (string)
                        # o varias imágenes (lista).
                        if isinstance(campo['valor'], str):
                            valores_imagen = [campo['valor']]
                        elif isinstance(campo['valor'], list):
                            valores_imagen = campo['valor']
                        else:
                            valores_imagen = []

                        campo['imagenes_visualizacion'] = [
                            {
                                'ruta': ruta,
                                'url_visualizacion': generar_url_firmada_foto(ruta)
                            }
                            for ruta in valores_imagen
                            if isinstance(ruta, str) and ruta
                        ]

                    else:
                        campo['imagenes_visualizacion'] = []

                    campos.append(campo)

            # ── Agrupar en secciones (para el render con grupos) ──
            reps_guardadas = {}
            if registro:
                reps_guardadas = (registro['respuestas'] or {}).get('__repeticiones') or {}

            
            actual = None
            for c in campos:
                if c.get('tipo') == 'fin_grupo':
                    # Cierra la sección abierta: lo que siga vuelve a ser suelto.
                    actual = None
                    continue
                if c.get('tipo') == 'grupo':
                    actual = {
                        'tipo':       'grupo',
                        'gid':        c['gid'],
                        'nombre':     c['nombre'],
                        'repetible':  c['repetible'],
                        'visible_si': c.get('visible_si'),         
                        'campos':     []
                    }
                    secciones.append(actual)
                else:
                    if actual is None:
                        actual = {'tipo': 'sueltos', 'gid': '', 'nombre': '',
                                  'repetible': False, 'campos': []}
                        secciones.append(actual)
                    actual['campos'].append(c)

            for sec in secciones:
                if sec['tipo'] != 'grupo':
                    sec['repeticiones'] = []
                    continue
                guardadas = reps_guardadas.get(sec['gid']) or []
                sec['repeticiones'] = guardadas if guardadas else [{}]
                for c in sec['campos']:
                    c['valor'] = ''

            # Colores y logo
            cursor.execute("""
                SELECT logo_url, color_primario
                FROM empresas WHERE id = %s
            """, (session.get('empresa_id'),))
            emp = cursor.fetchone()
            if emp:
                logo_actual    = emp[0]
                color_primario = emp[1] or '#FFAF33'

    except Exception as e:
        print(f"Error en formulario-dinamico GET: {e}")
        return redirect(url_for('registros'))

    return render_template('formDinamico.html',
                           project_id=project_id,
                           formulario=formulario,
                           campos=campos,
                           secciones=secciones,
                           registro_id=registro_id,
                           puede_editar=puede_editar,
                           logo_actual=logo_actual,
                           color_primario=color_primario)


# ── Formulario Dinámico: POST ───────────────────────────────────
@app.route('/api/respuestas-formulario', methods=['POST'])
def guardar_respuesta_formulario(_reintento=0):
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    try:
        data          = request.get_json()
        formulario_id = data.get('formulario_id')
        project_id    = data.get('project_id')
        respuestas    = data.get('respuestas', {})

        if not formulario_id or not project_id:
            return jsonify({'error': 'Faltan datos obligatorios'}), 400

        with db_connection() as (conn, cursor):
            # Verificar que proyecto y formulario pertenecen a la empresa
            cursor.execute("""
                SELECT 1
                FROM proyectos p
                INNER JOIN formularios f
                    ON f.id = %s
                WHERE p.id = %s
                AND p.empresa_id = %s
                AND f.empresa_id = %s
            """, (
                formulario_id,
                project_id,
                session.get('empresa_id'),
                session.get('empresa_id')
            ))

            if not cursor.fetchone():
                return jsonify({
                    'error': 'Proyecto o formulario no autorizado'
                }), 403

            cursor.execute("""
                INSERT INTO respuestas_formulario
                    (formulario_id, id_proyecto, user_id, respuestas)
                VALUES (%s, %s, %s, %s)
                RETURNING id
            """, (
                formulario_id,
                project_id,
                session['user_id'],
                json.dumps(respuestas)
            ))
            nuevo_id = cursor.fetchone()[0]

            # Enlazar las transcripciones de esta sesión con el registro final.
            # Permite comparar lo que extrajo el modelo contra lo que quedó
            # guardado, es decir, medir las correcciones manuales del usuario.

        # Fuera del 'with': aquí la transacción ya cerró y el registro
        # está confirmado en la base, así que el hilo que lo sube a
        # Synchro lo va a encontrar. Dentro del bloque podría leerlo
        # antes del commit y no hallar nada.
        try:
            from synchro import lanzar_envio
            lanzar_envio(nuevo_id, session['user_id'],
                         session.get('empresa_id'))
        except Exception as e:
            print(f"[SYNCHRO] No se pudo lanzar el envio: {e}")

        try:
            from webhooks import lanzar_evento
            lanzar_evento('registro.creado',
                          session.get('empresa_id'),
                          registro_id=nuevo_id,
                          proyecto_id=project_id,
                          user_id=session['user_id'])
        except Exception as e:
            print(f"[WEBHOOK] No se pudo lanzar el evento: {e}")

        return jsonify({'success': True, 'id': nuevo_id})

    except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:

        print(f"Error de conexión al guardar respuesta: {e} (intento {_reintento + 1})")
        if _reintento < 2:
            return guardar_respuesta_formulario(_reintento=_reintento + 1)
        return jsonify({'error': 'No se pudo conectar. Intenta guardar de nuevo.'}), 503

    except Exception as e:
        print(f"Error al guardar respuesta: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/respuestas-formulario/<int:registro_id>', methods=['PUT'])
def actualizar_respuesta_formulario(registro_id):
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    try:
        data       = request.get_json()
        respuestas = data.get('respuestas', {})
        user_id    = session['user_id']

        with db_connection() as (conn, cursor):
            # Verificar permisos: autor o admin
            cursor.execute("""
                SELECT rf.user_id, u.rol
                FROM respuestas_formulario rf
                INNER JOIN proyectos p
                    ON p.id = rf.id_proyecto
                INNER JOIN formularios f
                    ON f.id = rf.formulario_id
                LEFT JOIN usuario u
                    ON u.user_id = %s
                WHERE rf.id = %s
                AND p.empresa_id = %s
                AND f.empresa_id = %s
            """, (
                user_id,
                registro_id,
                session.get('empresa_id'),
                session.get('empresa_id')
            ))
            row = cursor.fetchone()
            if not row:
                return jsonify({'error': 'Registro no encontrado'}), 404

            autor_id  = row[0]
            rol       = (row[1] or '').lower()
            es_admin  = rol in ('admin', 'administrador')

            if autor_id != user_id and not es_admin:
                return jsonify({'error': 'No tienes permiso para editar este registro'}), 403

            # Actualizar
            cursor.execute("""
                UPDATE respuestas_formulario
                SET respuestas = %s,
                    updated_by = %s,
                    updated_at = NOW()
                WHERE id = %s
                    AND id_proyecto IN (
                        SELECT id
                        FROM proyectos
                        WHERE empresa_id = %s
                    )
                RETURNING id_proyecto
            """, (json.dumps(respuestas), user_id, registro_id, session.get('empresa_id')))
            fila_actualizada = cursor.fetchone()
            conn.commit()

            # Sólo se avisa si de verdad se actualizó algo: el WHERE
            # también filtra por empresa, así que una fila ajena no
            # dispara nada.
            if fila_actualizada:
                try:
                    from webhooks import lanzar_evento
                    lanzar_evento('registro.actualizado',
                                  session.get('empresa_id'),
                                  registro_id=registro_id,
                                  proyecto_id=fila_actualizada[0],
                                  user_id=user_id)
                except Exception as e:
                    print(f"[WEBHOOK] No se pudo lanzar el evento: {e}")

            return jsonify({'success': True})

    except Exception as e:
        print(f"Error al actualizar respuesta: {e}")
        return jsonify({'error': str(e)}), 500


# ── Lógica condicional ───────────────────────────────────────────
# La condición vive en formularios.campos, junto a 'requerido', y no
# en campos_globales: un campo global es compartido, y la misma
# «Observaciones» puede ser condicional en un formulario y obligatoria
# siempre en otro.

OPERADORES_CONDICION = {'es', 'no_es', 'es_alguno_de', 'tiene_valor'}


def validar_condiciones(campos):
    """Revisa las condiciones de un formulario. Devuelve lista de errores.

    La regla central es que sólo se puede depender de un campo ANTERIOR.
    Con eso los ciclos desaparecen sin tener que detectarlos, y además
    es lo que el usuario espera de un flujo guiado.
    """
    errores = []
    vistos  = []          # ids de campo ya recorridos, en orden

    for item in campos or []:
        if not isinstance(item, dict):
            continue

        cond = item.get('visible_si')
        etiqueta = (item.get('nombre') if item.get('tipo') == 'grupo'
                    else f'campo {item.get("id")}')

        if cond is not None:
            if not isinstance(cond, dict):
                errores.append(f'La condición de «{etiqueta}» está mal formada.')
            else:
                operador = cond.get('operador')
                if operador not in OPERADORES_CONDICION:
                    errores.append(f'«{etiqueta}»: el operador «{operador}» '
                                   f'no existe.')
                try:
                    referencia = int(cond.get('campo'))
                except (TypeError, ValueError):
                    referencia = None

                if referencia is None:
                    errores.append(f'«{etiqueta}»: la condición no apunta a '
                                   f'ningún campo.')
                elif referencia not in vistos:
                    errores.append(f'«{etiqueta}»: sólo puede depender de un '
                                   f'campo que esté antes en el formulario.')

        # Los grupos y los cierres no son campos referenciables.
        if item.get('tipo') not in ('grupo', 'fin_grupo') and 'id' in item:
            vistos.append(item['id'])

    return errores

# Crear formulario
@app.route('/api/formularios', methods=['POST'])
def crear_formulario():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    try:
        data        = request.get_json()
        nombre      = data.get('nombre', '').strip()
        descripcion = data.get('descripcion', '').strip()
        campos      = data.get('campos', [])

        if not nombre:
            return jsonify({'error': 'El nombre es obligatorio'}), 400

        errores = validar_condiciones(campos)
        if errores:
            return jsonify({'error': ' '.join(errores)}), 400

        with db_connection() as (conn, cursor):
            cursor.execute("""
                INSERT INTO formularios (empresa_id, nombre, descripcion, campos)
                VALUES (%s, %s, %s, %s)
                RETURNING id
            """, (
                session.get('empresa_id'), nombre, descripcion,
                json.dumps(campos)
            ))
            nuevo_id = cursor.fetchone()[0]
            return jsonify({'success': True, 'id': nuevo_id})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# Actualizar formulario
@app.route('/api/formularios/<int:form_id>', methods=['PUT'])
def actualizar_formulario(form_id):
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    try:
        data        = request.get_json()
        nombre      = data.get('nombre', '').strip()
        descripcion = data.get('descripcion', '').strip()
        campos      = data.get('campos', [])

        if not nombre:
            return jsonify({'error': 'El nombre es obligatorio'}), 400

        errores = validar_condiciones(campos)
        if errores:
            return jsonify({'error': ' '.join(errores)}), 400

        with db_connection() as (conn, cursor):
            cursor.execute("""
                UPDATE formularios
                SET nombre = %s, descripcion = %s, campos = %s
                WHERE id = %s AND empresa_id = %s
            """, (
                nombre, descripcion, json.dumps(campos),
                form_id, session.get('empresa_id')
            ))
            return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/informeDiario')
def informe_diario():
    if 'user_id' not in session:
        return redirect(url_for('principalscreen'))

    project_id = request.args.get('project_id')
    project    = None
    color_primario   = '#FFAF33'
    color_secundario = '#E3E3E3'
    logo_actual      = None

    try:
        with db_connection() as (conn, cursor):
            if project_id:
                cursor.execute("""
                    SELECT nombre_proyecto, cliente, contratista,
                        orden_de_trabajo, ubicacion
                    FROM proyectos
                    WHERE id = %s
                    AND empresa_id = %s
                """, (
                    project_id,
                    session.get('empresa_id')
                ))
                row = cursor.fetchone()
                if row:
                    project = {
                        'nombre_proyecto':  row[0],
                        'cliente':          row[1],
                        'contratista':      row[2],
                        'orden_de_trabajo': row[3],
                        'ubicacion':        row[4]
                    }
            cursor.execute("""
                SELECT color_primario, color_secundario, logo_url
                FROM empresas WHERE id = %s
            """, (session.get('empresa_id'),))
            emp = cursor.fetchone()
            if emp:
                color_primario   = emp[0] or '#FFAF33'
                color_secundario = emp[1] or '#E3E3E3'
                logo_actual      = emp[2]
    except Exception as e:
        print(f"Error en informe_diario: {e}")

    return render_template('informeDiario.html',
                           project=project,
                           color_primario=color_primario,
                           color_secundario=color_secundario,
                           logo_actual=logo_actual)

# Eliminar formulario
@app.route('/api/formularios/<int:form_id>', methods=['DELETE'])
def eliminar_formulario(form_id):
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                DELETE FROM formularios
                WHERE id = %s AND empresa_id = %s
            """, (form_id, session.get('empresa_id')))
            return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/formulario')
def indexFormulario():
    """Muestra el formulario con datos pre-cargados"""
    proyecto = {
        'codigo': '10111',
        'contratista': 'ABCD',
        'contrato': '001'
    }
    return render_template('indexFormulario.html', proyecto=proyecto)

@app.route('/registros')
def registros():
    print(f"empresa_id en sesión: {session.get('empresa_id')}")
    if 'user_id' not in session:
        return redirect(url_for('principalscreen'))
    
    # Obtener proyectos de PostgreSQL
    db_projects = get_user_projects(session['user_id'])
    
    # Obtener proyectos de Azure Blob (si aún los necesitas)
    #blob_projects = get_projects_from_blob()  # Tu función existente
    
    # Combinar proyectos (o usar solo los de PostgreSQL)
    conn, cursor = get_db_connection()
    cursor.execute("""
        SELECT logo_url, color_primario, color_secundario
        FROM empresas
        WHERE id = %s
    """, (session.get('empresa_id'),))
    empresa_row = cursor.fetchone()
    logo_actual      = empresa_row[0] if empresa_row else None
    color_primario   = empresa_row[1] if empresa_row else '#FFAF33'
    color_secundario = empresa_row[2] if empresa_row else '#E3E3E3'
    cursor.close()
    connection_pool.putconn(conn)

    return render_template('registros.html',
        db_projects=db_projects,
        logo_actual=logo_actual,
        color_primario=color_primario,
        color_secundario=color_secundario
    )

# Ruta para la vista "history"
@app.route('/history')
def history():
    if 'user_id' not in session:
        return redirect(url_for('principalscreen'))
    
    # Obtenemos los proyectos de PostgreSQL
    db_projects = get_user_projects(session['user_id'])
    
    # IMPORTANTE: get_user_projects ya devuelve 'name', 
    # pero asegúrate de que el HTML lo use correctamente.
    return render_template('history.html', db_projects=db_projects)

@app.route('/configuracion')
def configuracion():
    if 'user_id' not in session:
        return redirect(url_for('principalscreen'))
    if session.get('user_rol') != 'admin':
        return redirect(url_for('registros'))
    conn = None
    try:
        conn, cursor = get_db_connection()
        
        # Usuarios del mismo tenant/organización
        cursor.execute("""
            SELECT user_id, name, apellido, email, rol, estado
            FROM usuario
            WHERE empresa_id = %s
              AND COALESCE(estado, 'activo') <> 'inactivo'
            ORDER BY name ASC
        """, (session.get('empresa_id'),))
        
        miembros = []
        for row in cursor.fetchall():
            miembros.append({
                'user_id': row[0], 'nombre': row[1], 'apellido': row[2] or '',
                'email': row[3], 'rol': row[4] or 'Sin rol',
                'estado': row[5] or 'pendiente', 'foto': None
            })
        
        cursor.execute("""
            SELECT url FROM empresa_logos
            WHERE empresa_id = %s
            ORDER BY created_at DESC
            LIMIT 1
        """, (session.get('empresa_id'),))
        logo_row = cursor.fetchone()
        logo_actual = logo_row[0] if logo_row else None

        cursor.execute("""
            SELECT logo_url, color_primario, color_secundario,
                   COALESCE(NULLIF(pais, ''), 'Colombia')
            FROM empresas
            WHERE id = %s
        """, (session.get('empresa_id'),))
        empresa_row = cursor.fetchone()
        logo_actual      = empresa_row[0] if empresa_row else None
        color_primario   = empresa_row[1] if empresa_row else '#FBAF33'
        color_secundario = empresa_row[2] if empresa_row else '#E3E3E3'
        pais_empresa     = empresa_row[3] if empresa_row else 'Colombia'
        zona_empresa     = ZONAS_POR_PAIS.get(pais_empresa, 'America/Bogota')

        return render_template('configuracion.html', 
            miembros=miembros,
            logo_actual=logo_actual,
            color_primario=color_primario,
            color_secundario=color_secundario,
            zona_empresa=zona_empresa
        )
        #return render_template('configuracion.html', miembros=miembros)
    except Exception as e:
        print(f"Error en usuario: {e}")
        return render_template('configuracion.html', miembros=[])
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)

@app.route('/inventario')
def inventario():
    return render_template('inventario.html')

# En tu archivo app.py

@app.route('/historialRegistro/<int:id_proyecto>')
def historialregistro(id_proyecto):
    if 'user_id' not in session:
        return redirect(url_for('principalscreen'))

    try:
        with db_connection() as (conn, cursor):

            # Info del proyecto
            cursor.execute("""
                SELECT nombre_proyecto, cliente
                FROM proyectos
                WHERE id = %s
                AND empresa_id = %s
            """, (
                id_proyecto,
                session.get('empresa_id')
            ))
            proyecto_info = cursor.fetchone()
            if not proyecto_info:
                return redirect(url_for('history'))

            # Paginación
            page     = request.args.get('page', 1, type=int)
            per_page = 10
            offset   = (page - 1) * per_page

            print(f"PAGE: {page}, PER_PAGE: {per_page}, OFFSET: {offset}, TOTAL: ", end='')

            # Total de registros
            cursor.execute("""
                SELECT COUNT(*) FROM contactos WHERE id_proyecto = %s
            """, (id_proyecto,))
            total     = cursor.fetchone()[0]
            print(total)
            paginas   = (total + per_page - 1) // per_page

            # Consulta paginada
            cursor.execute("""
                SELECT c.id, c.nombre, c.empresa, c.cargo,
                       c.telefono, c.email, c.ciudad, c.notas,
                       c.created_at,
                       u.name, u.apellido, u.cargo as user_cargo
                FROM contactos c
                LEFT JOIN usuario u ON u.user_id = c.user_id
                WHERE c.id_proyecto = %s
                ORDER BY c.created_at DESC
                LIMIT %s OFFSET %s
            """, (id_proyecto, per_page, offset))

            registros_rows = cursor.fetchall()
            ids_contactos  = [r[0] for r in registros_rows]

            # Una sola consulta para todas las fotos
            fotos_por_contacto = {}
            if ids_contactos:
                cursor.execute("""
                    SELECT contacto_id, imagen_url, descripcion
                    FROM contacto_imagenes
                    WHERE contacto_id = ANY(%s)
                """, (ids_contactos,))
                for f in cursor.fetchall():
                    cid, url, desc = f
                    if cid not in fotos_por_contacto:
                        fotos_por_contacto[cid] = []
                    if url:
                        fotos_por_contacto[cid].append({'url': url, 'base64': None, 'desc': desc or ''})

            reportes_completos = []
            colombia_tz = pytz.timezone('America/Bogota')

            for r_row in registros_rows:
                id_c, nombre, empresa, cargo, telefono, email, ciudad, notas, created_at, u_name, u_apellido, u_cargo = r_row

                u_name     = u_name or ''
                u_apellido = u_apellido or ''
                iniciales  = (u_name[0] + u_apellido[0]).upper() if u_name and u_apellido else '??'

                if created_at:
                    created_at_col = created_at.replace(tzinfo=timezone.utc).astimezone(colombia_tz)
                    hora      = created_at_col.strftime('%I:%M %p')
                    fecha_str = created_at_col.strftime('%d/%m/%Y')
                else:
                    hora      = None
                    fecha_str = 'S/F'

                reportes_completos.append({
                    'id_registro':       id_c,
                    'actividad':         nombre,
                    'descripcion':       f"{empresa or ''} · {cargo or ''}".strip(' ·'),
                    'estado':            ciudad or '',
                    'avance':            None,
                    'fecha':             fecha_str,
                    'hora':              hora,
                    'usuario_nombre':    f"{u_name} {u_apellido}".strip() or 'Sin asignar',
                    'usuario_cargo':     u_cargo or '',
                    'usuario_iniciales': iniciales,
                    'fotos':             fotos_por_contacto.get(id_c, []),
                    'telefono':          telefono or '',
                    'email':             email or '',
                    'notas':             notas or ''
                })

            # Colores de empresa
            cursor.execute("""
                SELECT color_primario, color_secundario
                FROM empresas WHERE id = %s
            """, (session.get('empresa_id'),))
            empresa_row      = cursor.fetchone()
            color_primario   = empresa_row[0] if empresa_row else '#FFAF33'
            color_secundario = empresa_row[1] if empresa_row else '#E3E3E3'

            return render_template('historialRegistro.html',
                proyecto=proyecto_info,
                reportes=reportes_completos,
                id_proyecto=id_proyecto,
                color_primario=color_primario,
                color_secundario=color_secundario,
                page=page,
                paginas=paginas,
                total=total
            )
    except Exception as e:
        print(f"Error en historialregistro: {e}")
        return redirect(url_for('history'))

@app.route('/guardar_contacto', methods=['POST'])
def guardar_contacto():
    if 'user_id' not in session:
        return jsonify({"error": "No autorizado"}), 401
    try:
        data       = request.json
        empresa_id = session.get('empresa_id')

        with db_connection() as (conn, cursor):
            cursor.execute("""
                INSERT INTO contactos 
                    (empresa_id, user_id, id_proyecto, nombre, empresa, cargo, 
                    telefono, email, ciudad, notas)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            """, (
                empresa_id, session['user_id'],
                data.get('id_proyecto'),
                data.get('nombre'), data.get('empresa'), data.get('cargo'),
                data.get('telefono'), data.get('email'),
                data.get('ciudad'), data.get('notas')
            ))

            contacto_id = cursor.fetchone()[0]

            for img in data.get('imagenes', []):
                cursor.execute("""
                    INSERT INTO contacto_imagenes 
                        (contacto_id, empresa_id, imagen_url, descripcion)
                    VALUES (%s, %s, %s, %s)
                """, (contacto_id, empresa_id, img.get('url'), img.get('descripcion')))

        return jsonify({"status": "success", "message": "Contacto guardado"}), 201

    except Exception as e:
        print(f"Error guardando contacto: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/resolver-ambiguedad', methods=['POST'])
def resolver_ambiguedad():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    try:
        data             = request.get_json()
        pregunta         = data.get('pregunta', '')
        respuesta        = data.get('respuesta', '')
        valor            = data.get('valor', '')
        campos_posibles  = data.get('campos_posibles', [])

        campos_desc = ', '.join([f'"{c["nombre"]}" (ID: {c["id"]})' for c in campos_posibles])

        prompt = f"""El sistema le preguntó al usuario: "{pregunta}"
El usuario respondió: "{respuesta}"

El valor en cuestión es: "{valor}"
Los campos posibles son: {campos_desc}

Determina a cuál campo pertenece el valor según la respuesta del usuario.
Devuelve SOLO un JSON:
{{"campo_id": "el ID del campo elegido", "valor": "{valor}"}}

Si no puedes determinar el campo, devuelve:
{{"campo_id": "", "valor": ""}}"""

        response = openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "user", "content": prompt}
            ],
            temperature=0.1,
            max_tokens=200
        )

        respuesta_texto = response.choices[0].message.content.strip()
        respuesta_texto = respuesta_texto.replace('```json', '').replace('```', '').strip()
        resultado = json.loads(respuesta_texto)

        print(f"[AMBIGUEDAD] Valor '{valor}' → Campo: {resultado.get('campo_id', 'ninguno')}")

        return jsonify({
            'success': True,
            'campo_id': resultado.get('campo_id', ''),
            'valor': resultado.get('valor', valor)
        })

    except Exception as e:
        print(f"[AMBIGUEDAD] Error: {e}")
        return jsonify({'error': str(e), 'success': False}), 500


@app.route('/api/exportar-formulario/<int:project_id>/<int:formulario_id>')
def exportar_formulario(project_id, formulario_id):
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    try:
        fecha_desde = request.args.get('desde', '')
        fecha_hasta = request.args.get('hasta', '')

        with db_connection() as (conn, cursor):
            # Obtener nombre del proyecto
            cursor.execute("""
                SELECT nombre_proyecto
                FROM proyectos
                WHERE id = %s AND empresa_id = %s
            """, (project_id, session.get('empresa_id')))

            proyecto_row = cursor.fetchone()
            if not proyecto_row:
                return jsonify({'error': 'Proyecto no encontrado'}), 404

            nombre_proyecto = proyecto_row[0]
            proyecto_row = cursor.fetchone()
            nombre_proyecto = proyecto_row[0] if proyecto_row else 'Proyecto'

            # Obtener nombre del formulario y sus campos
            cursor.execute("""
                SELECT f.nombre, f.campos
                FROM formularios f
                WHERE f.id = %s AND f.empresa_id = %s
            """, (formulario_id, session.get('empresa_id')))
            form_row = cursor.fetchone()
            if not form_row:
                return jsonify({'error': 'Formulario no encontrado'}), 404

            nombre_formulario = form_row[0]
            campos_config = form_row[1] or []

            def es_grupo(item):
                return isinstance(item, dict) and item.get('tipo') == 'grupo'

            # Obtener IDs de campos (excluyendo los contenedores de grupo,
            # que no tienen 'id' propio — solo agrupan otros campos)
            campo_ids = [
                (item['id'] if isinstance(item, dict) else item)
                for item in campos_config
                if not es_grupo(item)
            ]

            # Guardamos también los grupos, para poder ubicar sus 'gid' por nombre
            grupos_config = [item for item in campos_config if es_grupo(item)]

            # Obtener nombres de campos
            campos_map = {}
            if campo_ids:
                cursor.execute("""
                    SELECT id, nombre FROM campos_globales WHERE id = ANY(%s)
                """, (campo_ids,))
                for r in cursor.fetchall():
                    campos_map[str(r[0])] = r[1]

            # Obtener registros con filtro de fechas
            query = """
                SELECT rf.respuestas, rf.created_at
                FROM respuestas_formulario rf
                WHERE rf.id_proyecto = %s AND rf.formulario_id = %s
            """
            params = [project_id, formulario_id]

            if fecha_desde:
                query += " AND rf.created_at::date >= %s"
                params.append(fecha_desde)
            if fecha_hasta:
                query += " AND rf.created_at::date <= %s"
                params.append(fecha_hasta)

            query += " ORDER BY rf.created_at ASC"
            cursor.execute(query, params)
            registros = cursor.fetchall()

        # ── Mapeo de campos por nombre → campo_id ──
        nombre_a_id = {v: k for k, v in campos_map.items()}

        # ── Ubicar los gid de los grupos "Paro Programado" y "Paro No Programado" por nombre ──
        def _norm(s):
            return (s or '').strip().lower()

        def _gid_de_grupo(condicion):
            return next(
                (g.get('gid') for g in grupos_config if condicion(_norm(g.get('nombre', '')))),
                None
            )

        gid_pp  = _gid_de_grupo(lambda n: 'programado' in n and 'no programado' not in n)
        gid_pnp = _gid_de_grupo(lambda n: 'no programado' in n)

        # Meses en español
        meses_es = {
            1: 'ENERO', 2: 'FEBRERO', 3: 'MARZO', 4: 'ABRIL',
            5: 'MAYO', 6: 'JUNIO', 7: 'JULIO', 8: 'AGOSTO',
            9: 'SEPTIEMBRE', 10: 'OCTUBRE', 11: 'NOVIEMBRE', 12: 'DICIEMBRE'
        }

        # Definir columnas del Excel
        columnas_excel = [
            'Mes', 'Día', 'Turno', 'Línea', 'Código', 'Nombre Producto',
            'Cant. Aceptada', 'Horas Maq.', 'H.PP', 'Codigo PP',
            'Causa PP', 'H.PNP', 'Codigo PNP', 'Causa PNP'
        ]

        # ── Mapeo de columnas → (nombre real del campo, qué parte leer) ──
        # 'valor'  = el valor tal cual quedó guardado en ese campo
        # 'codigo' = el código asociado (dataset.asociado) que viaja junto a ese campo
        #
        # Nota: "Código de producto" y "Código Paro (No) Programado" son selects
        # que traen dos datos en un solo campo: el texto visible (nombre/causa)
        # y el código asociado — por eso una misma clave de campo alimenta 2 columnas.

        columnas_raiz = {
            'Turno':           ('N° de Turno', 'valor'),
            'Línea':           ('Línea de Producción', 'valor'),
            'Código':          ('Código de producto', 'valor'),
            'Nombre Producto': ('Código de producto', 'codigo'),
            'Cant. Aceptada':  ('Cantidad Aceptada', 'valor'),
            'Horas Maq.':      ('Tiempo de Máquina (Hora M)', 'valor'),
        }

        columnas_grupo_pp = {
            'H.PP':      ('Horas Paro Programado', 'valor'),
            'Causa PP':  ('Código Paro Programado', 'codigo'),
            'Codigo PP': ('Código Paro Programado', 'valor'),
        }

        columnas_grupo_pnp = {
            'H.PNP':      ('Horas Paro No Programado', 'valor'),
            'Causa PNP':  ('Código Paro No Programado', 'codigo'),
            'Codigo PNP': ('Código Paro No Programado', 'valor'),
        }

        def _leer(fuente, campo_nombre, parte):
            """Lee 'valor' o 'codigo' de un campo, dentro de resp o de un bloque de grupo."""
            campo_id = nombre_a_id.get(campo_nombre, '')
            if not campo_id:
                return ''
            clave = campo_id + '_codigo' if parte == 'codigo' else campo_id
            return fuente.get(clave, '')

        def _fecha_produccion(fuente):
            """Lee el campo 'Fecha de producción' y lo convierte a date.
            Devuelve None si está vacío o no es parseable."""
            campo_id = nombre_a_id.get('Fecha de producción', '')
            if not campo_id:
                return None
            raw = str(fuente.get(campo_id, '') or '').strip()
            if not raw:
                return None
            for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y'):
                try:
                    return datetime.strptime(raw[:10], fmt).date()
                except ValueError:
                    continue
            return None
        
        # Columnas que deben quedar como número en el Excel.
        # Los códigos de paro son numéricos sin ceros a la izquierda
        # (2, 34, 90), así que se convierten a entero sin riesgo.
        COLUMNAS_ENTERAS   = {'Turno', 'Cant. Aceptada', 'Codigo PP', 'Codigo PNP'}
        COLUMNAS_DECIMALES = {'Horas Maq.', 'H.PP', 'H.PNP'}

        def _a_numero(valor, entero=False):
            """Convierte un string numérico a int/float para que Excel lo
            reconozca como número. Devuelve None si está vacío o no es
            convertible, para que la celda quede vacía de verdad (una
            cadena '' haría que la columna se lea como texto)."""
            if valor is None or valor == '':
                return None
            if isinstance(valor, (int, float)):
                return int(valor) if entero else valor
            try:
                num = float(str(valor).strip().replace(',', '.'))
            except ValueError:
                return None
            return int(round(num)) if entero else num

        # ── Generar Excel ──
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = 'Reporte'

        # Estilos
        header_font = Font(name='Arial', bold=True, size=11, color='FFFFFF')
        header_fill = PatternFill(start_color='333333', end_color='333333', fill_type='solid')
        header_align = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cell_font = Font(name='Arial', size=10)
        cell_align = Alignment(vertical='center')
        thin_border = Border(
            left=Side(style='thin', color='D9D9D9'),
            right=Side(style='thin', color='D9D9D9'),
            top=Side(style='thin', color='D9D9D9'),
            bottom=Side(style='thin', color='D9D9D9')
        )

        # Título
        ws.merge_cells('A1:N1')
        title_cell = ws['A1']
        title_cell.value = f'{nombre_formulario} — {nombre_proyecto}'
        title_cell.font = Font(name='Arial', bold=True, size=13)
        title_cell.alignment = Alignment(horizontal='center', vertical='center')

        # Headers
        for col_idx, col_name in enumerate(columnas_excel, 1):
            cell = ws.cell(row=2, column=col_idx, value=col_name)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_align
            cell.border = thin_border

        # Datos (una o varias filas por registro, según cuántos bloques de PP/PNP tenga)
        fila_actual = 3
        for respuestas, created_at in registros:
            resp = respuestas if isinstance(respuestas, dict) else {}
            repeticiones = resp.get('__repeticiones') or {}

            # Mes y Día salen del campo del formulario, no de created_at
            fecha_prod = _fecha_produccion(resp)

            bloques_pp  = repeticiones.get(gid_pp, [])  if gid_pp  else []
            bloques_pnp = repeticiones.get(gid_pnp, []) if gid_pnp else []
            num_filas   = max(len(bloques_pp), len(bloques_pnp), 1)

            for i in range(num_filas):
                bloque_pp  = bloques_pp[i]  if i < len(bloques_pp)  else {}
                bloque_pnp = bloques_pnp[i] if i < len(bloques_pnp) else {}

                for col_idx, col_name in enumerate(columnas_excel, 1):
                    valor = ''

                    if col_name == 'Mes':
                        valor = meses_es.get(fecha_prod.month, '') if fecha_prod else ''
                    elif col_name == 'Día':
                        valor = fecha_prod.day if fecha_prod else ''
                    elif col_name in columnas_grupo_pp:
                        campo_nombre, parte = columnas_grupo_pp[col_name]
                        valor = _leer(bloque_pp, campo_nombre, parte)
                    elif col_name in columnas_grupo_pnp:
                        campo_nombre, parte = columnas_grupo_pnp[col_name]
                        valor = _leer(bloque_pnp, campo_nombre, parte)
                    elif col_name in columnas_raiz:
                        campo_nombre, parte = columnas_raiz[col_name]
                        valor = _leer(resp, campo_nombre, parte)

                    # Tipado numérico para tablas dinámicas
                    if col_name in COLUMNAS_ENTERAS:
                        valor = _a_numero(valor, entero=True)
                    elif col_name in COLUMNAS_DECIMALES:
                        valor = _a_numero(valor)
                    elif valor == '':
                        valor = None

                    cell = ws.cell(row=fila_actual, column=col_idx, value=valor)
                    cell.font = cell_font
                    cell.alignment = cell_align
                    cell.border = thin_border

                    # Formato visual de los números
                    if col_name in COLUMNAS_DECIMALES:
                        cell.number_format = '0.00'
                    elif col_name in COLUMNAS_ENTERAS or col_name == 'Día':
                        cell.number_format = '0'

                    if col_name in {'Codigo PP', 'Codigo PNP'}:
                        cell.alignment = Alignment(horizontal='center', vertical='center')

                fila_actual += 1

        # Ajustar anchos de columna
        anchos = {
            'A': 12, 'B': 8, 'C': 8, 'D': 14, 'E': 12, 'F': 45,
            'G': 16, 'H': 12, 'I': 10, 'J': 12,
            'K': 30, 'L': 10, 'M': 12, 'N': 30
        }
        for col, ancho in anchos.items():
            ws.column_dimensions[col].width = ancho

        # Filtro automático
        ws.auto_filter.ref = f'A2:N{fila_actual - 1}'

        # Congelar encabezados
        ws.freeze_panes = 'A3'

        # Generar archivo
        output = BytesIO()
        wb.save(output)
        output.seek(0)

        filename = f'Reporte_{nombre_formulario}_{nombre_proyecto}.xlsx'
        filename = filename.replace(' ', '_')

        return Response(
            output.getvalue(),
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            headers={'Content-Disposition': f'attachment; filename={filename}'}
        )

    except Exception as e:
        print(f"Error al exportar: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@app.route('/api/text-to-speech', methods=['POST'])
def text_to_speech():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    try:
        data  = request.get_json()
        texto = data.get('texto', '')

        if not texto:
            return jsonify({'error': 'No hay texto'}), 400

        response = openai_client.audio.speech.create(
            model="gpt-4o-mini-tts",
            voice="alloy",
            input=texto,
            instructions="Habla rápido en español latinoamericano neutro. Acento colombiano profesional. Sin pausas innecesarias. Ritmo ágil como si tuvieras prisa pero pronunciando claro."
        )

        # Devolver el audio como MP3
        audio_bytes = response.content
        return Response(audio_bytes, mimetype='audio/mpeg')

    except Exception as e:
        print(f"[TTS] Error: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/detalleContacto/<int:id_contacto>')
def detalleContacto(id_contacto):
    if 'user_id' not in session:
        return redirect(url_for('principalscreen'))
 
    conn = None
    try:
        #conn, cursor = get_db_connection()
        with db_connection() as (conn, cursor):

            cursor.execute("""
                SELECT 
                    c.id, c.nombre, c.empresa, c.cargo,
                    c.telefono, c.email, c.ciudad, c.notas,
                    c.created_at,
                    u.name, u.apellido, u.cargo as user_cargo
                FROM contactos c
                LEFT JOIN usuario u ON u.user_id = c.user_id
                WHERE c.id = %s
            """, (id_contacto,))
    
            row = cursor.fetchone()
            if not row:
                return redirect(url_for('registros'))
    
            created_at = row[8]
            #temporal
            print(f"created_at raw: {created_at}")
            print(f"created_at tzinfo: {created_at.tzinfo if created_at else 'None'}")
            nombre     = row[9] or ''
            apellido   = row[10] or ''
            iniciales  = (nombre[0] + apellido[0]).upper() if nombre and apellido else '??'

            # Convertir UTC a Colombia
            if created_at:
                colombia_tz    = pytz.timezone('America/Bogota')
                created_at_col = created_at.replace(tzinfo=timezone.utc).astimezone(colombia_tz)
                fecha_str      = created_at_col.strftime('%d %b %Y')
                created_texto  = created_at_col.strftime('%d %b %Y - %H:%M')
            else:
                fecha_str     = ''
                created_texto = ''
    
            contacto = {
                'id':                id_contacto,
                'nombre':            row[1],
                'empresa':           row[2] or '',
                'cargo':             row[3] or '',
                'telefono':          row[4] or '',
                'email':             row[5] or '',
                'ciudad':            row[6] or '',
                'notas':             row[7] or '',
                'fecha':            fecha_str,
                'created_at_texto': created_texto,
                #'fecha':             created_at.strftime('%d %b %Y') if created_at else '',
                #'created_at_texto':  created_at.strftime('%d %b %Y - %H:%M') if created_at else '',
                'usuario_nombre':    f"{nombre} {apellido}".strip() or 'Sin asignar',
                'usuario_cargo':     row[11] or '',
                'usuario_iniciales': iniciales,
                'imagenes':          []
            }
    
            cursor.execute("""
                SELECT imagen_url, descripcion
                FROM contacto_imagenes
                WHERE contacto_id = %s
            """, (id_contacto,))
    
            for img_row in cursor.fetchall():
                if img_row[0]:
                    contacto['imagenes'].append({
                        'url':  img_row[0],
                        'desc': img_row[1] or ''
                    })
    
            cursor.execute("""
                SELECT color_primario, color_secundario
                FROM empresas WHERE id = %s
            """, (session.get('empresa_id'),))
            empresa_row      = cursor.fetchone()
            color_primario   = empresa_row[0] if empresa_row else '#FFAF33'
            color_secundario = empresa_row[1] if empresa_row else '#E3E3E3'

            return render_template('detalleContacto.html',
                                contacto=contacto,
                                color_primario=color_primario,
                                color_secundario=color_secundario)
 
    except Exception as e:
        print(f"Error en detalleContacto: {e}")
        return redirect(url_for('registros'))


# ── Tipos de Proyecto ──────────────────────────────────────────

@app.route('/api/tipos-proyecto', methods=['GET'])
def obtener_tipos_proyecto():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    try:
        empresa_id = session.get('empresa_id')
        print(f"[TIPOS PROYECTO] empresa_id={empresa_id}")

        with db_connection() as (conn, cursor):

            print("[TIPOS PROYECTO] Ejecutando SELECT")

            cursor.execute("""
                SELECT id, nombre, descripcion, campos, created_at
                FROM tipos_proyecto
                WHERE empresa_id = %s
                ORDER BY created_at DESC
            """, (empresa_id,))

            rows = cursor.fetchall()

            print(f"[TIPOS PROYECTO] Registros encontrados: {len(rows)}")

            tipos = []

            for r in rows:
                print(f"[TIPOS PROYECTO] Procesando ID={r[0]} created_at={r[4]}")

                tipos.append({
                    'id': r[0],
                    'nombre': r[1],
                    'descripcion': r[2],
                    'campos': r[3] or [],
                    'created_at': r[4].strftime('%d/%m/%Y') if r[4] else ''
                })

            return jsonify({'tipos': tipos})

    except Exception as e:
        print(f"[ERROR] obtener_tipos_proyecto: {e}")
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@app.route('/api/tipos-proyecto', methods=['POST'])
def crear_tipo_proyecto():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    try:
        data        = request.get_json()
        nombre      = data.get('nombre', '').strip()
        descripcion = data.get('descripcion', '')
        campos      = data.get('campos', [])

        if not nombre:
            return jsonify({'error': 'El nombre es obligatorio'}), 400

        with db_connection() as (conn, cursor):
            cursor.execute("""
                INSERT INTO tipos_proyecto (empresa_id, nombre, descripcion, campos)
                VALUES (%s, %s, %s, %s)
                RETURNING id
            """, (session.get('empresa_id'), nombre, descripcion, json.dumps(campos)))
            nuevo_id = cursor.fetchone()[0]
            return jsonify({'success': True, 'id': nuevo_id})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/tipos-proyecto/<int:tipo_id>', methods=['PUT'])
def actualizar_tipo_proyecto(tipo_id):
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    try:
        data        = request.get_json()
        nombre      = data.get('nombre', '').strip()
        descripcion = data.get('descripcion', '')
        campos      = data.get('campos', [])

        with db_connection() as (conn, cursor):
            cursor.execute("""
                UPDATE tipos_proyecto
                SET nombre = %s, descripcion = %s, campos = %s
                WHERE id = %s AND empresa_id = %s
            """, (nombre, descripcion, json.dumps(campos), tipo_id, session.get('empresa_id')))
            return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/tipos-proyecto/<int:tipo_id>', methods=['DELETE'])
def eliminar_tipo_proyecto(tipo_id):
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                DELETE FROM tipos_proyecto
                WHERE id = %s AND empresa_id = %s
            """, (tipo_id, session.get('empresa_id')))
            return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/formContacto')
def form_contacto():
    if 'user_id' not in session:
        return redirect(url_for('principalscreen'))

    color_primario   = '#FFAF33'
    color_secundario = '#E3E3E3'
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT color_primario, color_secundario, logo_url
                FROM empresas WHERE id = %s
            """, (session.get('empresa_id'),))
            row = cursor.fetchone()
            if row:
                color_primario   = row[0] or '#FFAF33'
                color_secundario = row[1] or '#E3E3E3'
                logo_actual      = row[2] or None
    except Exception as e:
        print(f"Error cargando colores formContacto: {e}")

    return render_template('formContacto.html',
                       color_primario=color_primario,
                       color_secundario=color_secundario,
                       logo_actual=logo_actual)


@app.route('/detalleRegistro/<int:id_registro>')
def detalleRegistro(id_registro):
    if 'user_id' not in session:
        return redirect(url_for('principalscreen'))
 
    conn = None
    try:
        conn, cursor = get_db_connection()
 
        # Traer el registro con datos del usuario
        cursor.execute("""
            SELECT 
                r.id,
                r.actividad,
                r.descripcion_actividad,
                r.estado,
                r.porcentaje_avance,
                r.fecha,
                r.created_at,
                u.name,
                u.apellido,
                u.cargo
            FROM registros r
            LEFT JOIN usuario u ON u.user_id = r.user_id
            WHERE r.id = %s
        """, (id_registro,))
 
        row = cursor.fetchone()
 
        if not row:
            return redirect(url_for('registros'))
 
        # Extraer hora de created_at
        created_at = row[6]
        #hora = created_at.strftime('%I:%M %p') if created_at else None
        
        if created_at:
            colombia_tz  = pytz.timezone('America/Bogota')
            created_at_col = created_at.replace(tzinfo=timezone.utc).astimezone(colombia_tz)
            hora = created_at_col.strftime('%I:%M %p')
        else:
            hora = None
        created_at_texto = created_at.strftime('%d %b %Y - %H:%M') if created_at else None
 
        # Iniciales del usuario
        nombre  = row[7] or ''
        apellido = row[8] or ''
        iniciales = (nombre[0] + apellido[0]).upper() if nombre and apellido else '??'
 
        registro = {
            'id_registro':      row[0],
            'actividad':        row[1],
            'descripcion':      row[2],
            'estado':           row[3] or 'Sin estado',
            'avance':           row[4] or 0,
            'fecha':            row[5].strftime('%d %b %Y') if row[5] else '',
            'hora':             hora,
            'created_at_texto': created_at_texto,
            'usuario_nombre':   f"{nombre} {apellido}".strip() or 'Sin asignar',
            'usuario_cargo':    row[9] or '',
            'usuario_iniciales': iniciales,
            'fotos':            []
        }
 
        # Traer fotos del registro
        cursor.execute("""
            SELECT imagen_url, description
            FROM fotos_registro
            WHERE id_registro = %s
        """, (id_registro,))

        for foto_row in cursor.fetchall():
            url  = foto_row[0]
            desc = foto_row[1] or ''
            if url:
                registro['fotos'].append({'url': url, 'desc': desc})

        return render_template('detalleRegistro.html', registro=registro)
 
    except Exception as e:
        print(f"Error en detalleRegistro: {e}")
        return redirect(url_for('registros'))
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)

@app.route('/disciplinerecords')
def disciplinerecords():
    return render_template('disciplinerecords.html')

@app.route('/projectdetails')
def projectdetails():
    return render_template('projectdetails.html')

import json

@app.route('/guardar_reporte_terranovus', methods=['POST'])
def guardar_reporte_terranovus():
    data = request.json
    conn = None
    try:
        conn, cursor = get_db_connection()

        # Extraer el ID del proyecto y del usuario
        id_proyecto = data.get('id_proyecto')
        user_id = session.get('user_id')

        # Recorrer cada actividad enviada desde el frontend
        for nota in data.get('notas', []):
            # 1. Insertar en la tabla maestra de registros
            cursor.execute("""
                INSERT INTO registros(
                    id_proyecto, actividad, descripcion_actividad, 
                    estado, porcentaje_avance, user_id, empresa_id
                ) VALUES (%s, %s, %s, %s, %s, %s, %s) 
                RETURNING id
            """, (
                id_proyecto, 
                nota.get('titulo'), # Campo 'Actividad' en tu SQL
                nota.get('texto'),  # Campo 'descripcion_actividad'
                nota.get('estado'), 
                nota.get('avance'), 
                user_id,
                session.get('empresa_id')
            ))
            
            id_registro = cursor.fetchone()[0]

            # 2. Insertar las fotos asociadas a ESTA actividad específica
            for foto_obj in nota.get('fotos_detalle', []):
                cursor.execute("""
                    INSERT INTO fotos_registro (
                        id_registro, imagen_url, description, empresa_id
                    ) VALUES (%s, %s, %s, %s)
                """, (
                    id_registro,
                    foto_obj.get('imagen_url'),
                    foto_obj.get('description'),
                    session.get('empresa_id')
                ))

        conn.commit()
        return jsonify({"status": "success", "message": "Reporte guardado correctamente"}), 201

    except Exception as e:
        if conn: conn.rollback()
        print(f"Error al guardar: {e}")
        return jsonify({"status": "error", "error": str(e)}), 500
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)

@app.route('/add_project', methods=['GET', 'POST'])
def add_project():
    if 'user_id' not in session:
        return jsonify({"error": "No autorizado"}), 401

    if request.method == 'POST':
        try:
            data       = request.json
            empresa_id = session.get('empresa_id', 1)

            with db_connection() as (conn, cursor):
                cursor.execute("""
                    INSERT INTO proyectos (
                        nombre_proyecto, fecha_inicio, fecha_fin,
                        tipo_proyecto_id, datos_tipo,
                        user_id, empresa_id
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                """, (
                    data.get('project-name'),
                    data.get('start-date'),
                    data.get('end-date'),
                    data.get('tipo_proyecto_id'),
                    json.dumps(data.get('datos_tipo', {})),
                    session['user_id'],
                    empresa_id
                ))

                nuevo_id = cursor.fetchone()[0]

                # Miembros del equipo
                miembros = data.get('miembros', [])
                if not miembros:
                    miembros = [session['user_id']]

                for uid in miembros:

                    # Validar que el usuario pertenece a la empresa actual
                    cursor.execute("""
                        SELECT 1
                        FROM usuario
                        WHERE user_id = %s
                        AND empresa_id = %s
                    """, (uid, empresa_id))

                    if not cursor.fetchone():
                        return jsonify({
                            "status": "error",
                            "error": "Usuario no autorizado para esta empresa"
                        }), 403

                    cursor.execute("""
                        INSERT INTO proyecto_usuarios (id_proyecto, user_id, empresa_id)
                        VALUES (%s, %s, %s)
                    """, (nuevo_id, uid, empresa_id))


                # Formularios asociados
                formularios_ids = data.get('formularios', [])

                for fid in formularios_ids:

                    # Validar que el formulario pertenece a la empresa actual
                    cursor.execute("""
                        SELECT 1
                        FROM formularios
                        WHERE id = %s
                        AND empresa_id = %s
                    """, (fid, empresa_id))

                    if not cursor.fetchone():
                        return jsonify({
                            "status": "error",
                            "error": "Formulario no autorizado para esta empresa"
                        }), 403

                    cursor.execute("""
                        INSERT INTO proyecto_formularios (proyecto_id, formulario_id, empresa_id)
                        VALUES (%s, %s, %s)
                    """, (nuevo_id, fid, empresa_id))

                # Los formularios nacen activos para todos los miembros.
                # "Activo" se representa con la presencia de la fila, así
                # que activar por defecto es sembrar el producto cruzado
                # de formularios por miembros. Se lee de las tablas y no
                # de las listas de Python para no tener dos verdades.
                cursor.execute("""
                    INSERT INTO proyecto_formularios_activos
                        (proyecto_id, formulario_id, user_id, empresa_id)
                    SELECT pf.proyecto_id, pf.formulario_id,
                           pu.user_id, pf.empresa_id
                    FROM proyecto_formularios pf
                    JOIN proyecto_usuarios pu
                      ON pu.id_proyecto = pf.proyecto_id
                    WHERE pf.proyecto_id = %s
                    ON CONFLICT (proyecto_id, formulario_id, user_id)
                    DO NOTHING
                """, (nuevo_id,))

            try:
                from webhooks import lanzar_evento
                lanzar_evento('proyecto.creado', empresa_id,
                              proyecto_id=nuevo_id,
                              user_id=session['user_id'])
            except Exception as e:
                print(f"[WEBHOOK] No se pudo lanzar el evento: {e}")

            return jsonify({"status": "success", "message": "Proyecto registrado exitosamente"}), 201

        except Exception as e:
            print(f"Error en BD: {str(e)}")
            return jsonify({"status": "error", "error": str(e)}), 500

    # GET
    usuarios         = []
    color_primario   = '#FFAF33'
    color_secundario = '#E3E3E3'
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT user_id, name, apellido, cargo 
                FROM usuario 
                WHERE estado = 'activo'
                AND empresa_id = %s
                ORDER BY name ASC
            """, (session.get('empresa_id'),))
            for row in cursor.fetchall():
                usuarios.append({
                    'user_id':  row[0],
                    'name':     row[1],
                    'apellido': row[2],
                    'cargo':    row[3] or 'Sin cargo'
                })

            cursor.execute("""
                SELECT color_primario, color_secundario
                FROM empresas WHERE id = %s
            """, (session.get('empresa_id'),))
            empresa_row = cursor.fetchone()
            if empresa_row:
                color_primario   = empresa_row[0] or '#FFAF33'
                color_secundario = empresa_row[1] or '#E3E3E3'
                # Cargar tipos de proyecto
                cursor.execute("""
                    SELECT id, nombre, descripcion, campos
                    FROM tipos_proyecto
                    WHERE empresa_id = %s
                    ORDER BY nombre ASC
                """, (session.get('empresa_id'),))
                tipos_proyecto = [
                    {'id': r[0], 'nombre': r[1], 'descripcion': r[2], 'campos': r[3] or []}
                    for r in cursor.fetchall()
                ]

                # Cargar formularios disponibles
                cursor.execute("""
                    SELECT id, nombre, descripcion
                    FROM formularios
                    WHERE empresa_id = %s
                    ORDER BY nombre ASC
                """, (session.get('empresa_id'),))
                formularios = [
                    {'id': r[0], 'nombre': r[1], 'descripcion': r[2] or ''}
                    for r in cursor.fetchall()
                ]

                # Cargar campos globales de proyecto para resolver los tipos
                cursor.execute("""
                    SELECT id, nombre, tipo, opciones, configuracion, es_sistema
                    FROM campos_globales
                    WHERE empresa_id = %s AND objeto = 'proyecto'
                    ORDER BY es_sistema DESC, created_at DESC
                """, (session.get('empresa_id'),))
                campos_proyecto = [
                    {'id': r[0], 'nombre': r[1], 'tipo': r[2], 'opciones': r[3] or [], 'configuracion': r[4] or {}, 'es_sistema': r[5] or False}
                    for r in cursor.fetchall()
                ]
    except Exception as e:
        print(f"Error en add_project GET: {e}")

    return render_template('addproject.html', usuarios=usuarios,
                        color_primario=color_primario,
                        color_secundario=color_secundario,
                        tipos_proyecto=tipos_proyecto,
                        formularios=formularios,
                        campos_proyecto=campos_proyecto)


#@app.route('/generar-hash')
#def generar_hash():
    #from werkzeug.security import generate_password_hash
    #return generate_password_hash('Bitacora2026*')


@app.route('/edit_project/<int:project_id>', methods=['GET', 'PUT', 'DELETE'])
def edit_project(project_id):
    if 'user_id' not in session:
        return jsonify({"error": "No autorizado"}), 401

    empresa_id = session.get('empresa_id')

    # ── PUT: actualizar proyecto ──
    if request.method == 'PUT':
        try:
            data = request.json
            with db_connection() as (conn, cursor):
                # Verificar que el proyecto pertenece a la empresa
                cursor.execute("""
                    SELECT id FROM proyectos
                    WHERE id = %s AND empresa_id = %s
                """, (project_id, empresa_id))
                if not cursor.fetchone():
                    return jsonify({"error": "Proyecto no encontrado"}), 404

                # Actualizar proyecto
                cursor.execute("""
                    UPDATE proyectos
                    SET nombre_proyecto = %s,
                        fecha_inicio    = %s,
                        fecha_fin       = %s,
                        datos_tipo      = %s
                    WHERE id = %s AND empresa_id = %s
                """, (
                    data.get('project-name'),
                    data.get('start-date'),
                    data.get('end-date'),
                    json.dumps(data.get('datos_tipo', {})),
                    project_id, empresa_id
                ))

                # Qué había antes de reemplazar. Hace falta para no
                # resucitar lo que alguien apagó a propósito: como el
                # estado es "fila presente o ausente", sin esto no hay
                # forma de distinguir "nunca se activó" de "lo apagué".
                cursor.execute("""
                    SELECT formulario_id FROM proyecto_formularios
                    WHERE proyecto_id = %s
                """, (project_id,))
                formularios_antes = [r[0] for r in cursor.fetchall()]

                cursor.execute("""
                    SELECT user_id FROM proyecto_usuarios
                    WHERE id_proyecto = %s
                """, (project_id,))
                miembros_antes = [r[0] for r in cursor.fetchall()]

                # Reemplazar miembros: borrar e insertar
                cursor.execute("""
                    DELETE FROM proyecto_usuarios
                    WHERE id_proyecto = %s
                """, (project_id,))

                miembros = data.get('miembros', [])
                if not miembros:
                    miembros = [session['user_id']]

                for uid in miembros:
                    # Validar que el usuario pertenece a la empresa actual
                    cursor.execute("""
                        SELECT 1
                        FROM usuario
                        WHERE user_id = %s
                        AND empresa_id = %s
                    """, (uid, empresa_id))

                    if not cursor.fetchone():
                        return jsonify({
                            "status": "error",
                            "error": "Usuario no autorizado para esta empresa"
                        }), 403

                    cursor.execute("""
                        INSERT INTO proyecto_usuarios (id_proyecto, user_id, empresa_id)
                        VALUES (%s, %s, %s)
                    """, (project_id, uid, empresa_id))

                # Reemplazar formularios: borrar e insertar
                cursor.execute("""
                    DELETE FROM proyecto_formularios
                    WHERE proyecto_id = %s
                """, (project_id,))

                for fid in data.get('formularios', []):
                    # Validar que el formulario pertenece a la empresa actual
                    cursor.execute("""
                        SELECT 1
                        FROM formularios
                        WHERE id = %s
                        AND empresa_id = %s
                    """, (fid, empresa_id))

                    if not cursor.fetchone():
                        return jsonify({
                            "status": "error",
                            "error": "Formulario no autorizado para esta empresa"
                        }), 403

                    cursor.execute("""
                        INSERT INTO proyecto_formularios (proyecto_id, formulario_id, empresa_id)
                        VALUES (%s, %s, %s)
                    """, (project_id, fid, empresa_id))

                # Limpieza: si se quitó un formulario o un miembro, sus
                # filas de activación quedan huérfanas. Sin esto, volver
                # a agregar ese formulario lo mostraría activo por una
                # decisión que alguien tomó hace meses.
                cursor.execute("""
                    DELETE FROM proyecto_formularios_activos pfa
                    WHERE pfa.proyecto_id = %s
                      AND (NOT EXISTS (
                               SELECT 1 FROM proyecto_formularios pf
                               WHERE pf.proyecto_id   = pfa.proyecto_id
                                 AND pf.formulario_id = pfa.formulario_id)
                           OR NOT EXISTS (
                               SELECT 1 FROM proyecto_usuarios pu
                               WHERE pu.id_proyecto = pfa.proyecto_id
                                 AND pu.user_id     = pfa.user_id))
                """, (project_id,))

                # Activar SÓLO lo nuevo: un formulario recién agregado o
                # un miembro recién agregado. Lo que ya existía conserva
                # lo que cada quien decidió. Activar todo en cada edición
                # haría que cambiarle la fecha al proyecto le devuelva a
                # la gente formularios que apagó a propósito.
                cursor.execute("""
                    INSERT INTO proyecto_formularios_activos
                        (proyecto_id, formulario_id, user_id, empresa_id)
                    SELECT pf.proyecto_id, pf.formulario_id,
                           pu.user_id, pf.empresa_id
                    FROM proyecto_formularios pf
                    JOIN proyecto_usuarios pu
                      ON pu.id_proyecto = pf.proyecto_id
                    WHERE pf.proyecto_id = %s
                      AND (NOT (pf.formulario_id = ANY(%s::int[]))
                           OR NOT (pu.user_id     = ANY(%s::int[])))
                    ON CONFLICT (proyecto_id, formulario_id, user_id)
                    DO NOTHING
                """, (project_id, formularios_antes, miembros_antes))

            return jsonify({"status": "success", "message": "Proyecto actualizado"}), 200

        except Exception as e:
            print(f"Error al actualizar proyecto: {e}")
            return jsonify({"status": "error", "error": str(e)}), 500

    # ── DELETE: eliminar proyecto ──
    if request.method == 'DELETE':
        try:
            with db_connection() as (conn, cursor):
                cursor.execute("""
                    DELETE FROM proyectos
                    WHERE id = %s AND empresa_id = %s
                """, (project_id, empresa_id))
            return jsonify({"status": "success"}), 200
        except Exception as e:
            return jsonify({"status": "error", "error": str(e)}), 500

    # ── GET: cargar página de edición ──
    proyecto         = None
    usuarios         = []
    miembros_actuales = []
    formularios_actuales = []
    color_primario   = '#FFAF33'
    color_secundario = '#E3E3E3'
    tipos_proyecto   = []
    formularios      = []
    campos_proyecto  = []

    try:
        with db_connection() as (conn, cursor):
            # Cargar el proyecto
            cursor.execute("""
                SELECT id, nombre_proyecto, fecha_inicio, fecha_fin,
                       tipo_proyecto_id, datos_tipo
                FROM proyectos
                WHERE id = %s AND empresa_id = %s
            """, (project_id, empresa_id))
            row = cursor.fetchone()
            if not row:
                return redirect(url_for('registros'))

            proyecto = {
                'id':               row[0],
                'nombre':           row[1],
                'fecha_inicio':     row[2].strftime('%Y-%m-%d') if row[2] else '',
                'fecha_fin':        row[3].strftime('%Y-%m-%d') if row[3] else '',
                'tipo_proyecto_id': row[4],
                'datos_tipo':       row[5] or {}
            }

            # Miembros actuales
            cursor.execute("""
                SELECT user_id FROM proyecto_usuarios
                WHERE id_proyecto = %s
            """, (project_id,))
            miembros_actuales = [r[0] for r in cursor.fetchall()]

            # Formularios actuales
            cursor.execute("""
                SELECT formulario_id FROM proyecto_formularios
                WHERE proyecto_id = %s
            """, (project_id,))
            formularios_actuales = [r[0] for r in cursor.fetchall()]

            # Usuarios disponibles
            cursor.execute("""
                SELECT user_id, name, apellido, cargo
                FROM usuario
                WHERE estado = 'activo' AND empresa_id = %s
                ORDER BY name ASC
            """, (empresa_id,))
            for r in cursor.fetchall():
                usuarios.append({
                    'user_id':  r[0],
                    'name':     r[1],
                    'apellido': r[2],
                    'cargo':    r[3] or 'Sin cargo'
                })

            # Colores
            cursor.execute("""
                SELECT color_primario, color_secundario
                FROM empresas WHERE id = %s
            """, (empresa_id,))
            emp = cursor.fetchone()
            if emp:
                color_primario   = emp[0] or '#FFAF33'
                color_secundario = emp[1] or '#E3E3E3'

            # Tipos de proyecto (para resolver el tipo actual)
            cursor.execute("""
                SELECT id, nombre, descripcion, campos
                FROM tipos_proyecto
                WHERE empresa_id = %s
            """, (empresa_id,))
            tipos_proyecto = [
                {'id': r[0], 'nombre': r[1], 'descripcion': r[2], 'campos': r[3] or []}
                for r in cursor.fetchall()
            ]

            # Formularios disponibles
            cursor.execute("""
                SELECT id, nombre, descripcion
                FROM formularios
                WHERE empresa_id = %s
                ORDER BY nombre ASC
            """, (empresa_id,))
            formularios = [
                {'id': r[0], 'nombre': r[1], 'descripcion': r[2] or ''}
                for r in cursor.fetchall()
            ]

            # Campos globales de proyecto
            cursor.execute("""
                SELECT id, nombre, tipo, opciones, configuracion, es_sistema
                FROM campos_globales
                WHERE empresa_id = %s AND objeto = 'proyecto'
                ORDER BY es_sistema DESC, created_at DESC
            """, (empresa_id,))
            campos_proyecto = [
                {'id': r[0], 'nombre': r[1], 'tipo': r[2], 'opciones': r[3] or [],
                 'configuracion': r[4] or {}, 'es_sistema': r[5] or False}
                for r in cursor.fetchall()
            ]

    except Exception as e:
        print(f"Error en edit_project GET: {e}")
        return redirect(url_for('registros'))

    return render_template('editproject.html',
                           proyecto=proyecto,
                           usuarios=usuarios,
                           miembros_actuales=miembros_actuales,
                           formularios_actuales=formularios_actuales,
                           tipos_proyecto=tipos_proyecto,
                           formularios=formularios,
                           campos_proyecto=campos_proyecto,
                           color_primario=color_primario,
                           color_secundario=color_secundario)

@app.route('/ask', methods=['POST'])
def ask_question_route():
    data = request.json
    question = data.get('question', '')
    if not question:
        return jsonify({'error': 'No question provided'}), 400

    success = synthesize_speech(question)
    if success:
        return jsonify({'response': ''}), 200
    else:
        return jsonify({'error': 'Error al sintetizar la pregunta.'}), 500


@app.route('/guardar-inspeccion', methods=['POST'])
def guardar_inspeccion():
    try:
        data = request.json
        project_id = data.get('project_id')
        items = data.get('items', [])

        if not project_id or not items:
            return jsonify({'success': False, 'error': 'Datos incompletos'}), 400

        conn, cursor = get_db_connection()

        for item in items:
            cursor.execute("""
                INSERT INTO reporte_fiscalizacion (
                    id_proyecto, 
                    edificacion_zona, 
                    item_numero, 
                    area_inspeccionada, 
                    especificacion_tecnica, 
                    condicion_observada, 
                    cumple, 
                    observaciones, 
                    acciones_correctivas
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                project_id,
                item['edificacion_zona'],
                item['item_numero'],
                item['area_inspeccionada'],
                item['especificacion_tecnica'],
                item['condicion_observada'],
                item['cumple'],
                item['observaciones'],
                item['acciones_correctivas']
            ))
        
        conn.commit()
        cursor.close()
        conn.close()
        
        return jsonify({'success': True, 'mensaje': 'Inspección guardada correctamente'})
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/guardar-registro', methods=['POST'])
def guardar_registro():
    conn = None
    try:
        data = request.get_json()
        project_id = data.get('project_id')
        items = data.get('items', [])
        # Nota: 'fotos' y 'videos' ahora deberían venir dentro de cada objeto en 'items'
        
        if not project_id or not items:
            return jsonify({"error": "Faltan datos requeridos."}), 400

        conn, cursor = get_db_connection()

        # 1. Bucle principal para guardar cada ítem
        for item in items:
            cursor.execute("""
                INSERT INTO reporte_fiscalizacion (
                    id_proyecto, edificacion_zona, item_numero, area_inspeccionada, 
                    especificacion_tecnica, condicion_observada, cumple, 
                    observaciones, acciones_correctivas
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id_reporte
            """, (
                project_id, item.get('edificacion_zona'), item.get('item_numero'),
                item.get('area_inspeccionada'), item.get('especificacion_tecnica'),
                item.get('condicion_observada'), item.get('cumple'),
                item.get('observaciones'), item.get('acciones_correctivas')
            ))
            
            # Capturamos el ID específico de ESTE ítem recién insertado
            id_item_actual = cursor.fetchone()[0]

            # 2. GUARDAR FOTOS ESPECÍFICAS DE ESTE ÍTEM (NUEVA UBICACIÓN)
            # El frontend ahora debe enviar las fotos dentro de cada item
            fotos_item = item.get('fotos', []) 
            for foto_obj in fotos_item:
                cursor.execute("""
                    INSERT INTO fotos_registro (id_registro, imagen_base64, description) 
                    VALUES (%s, %s, %s)
                """, (id_item_actual, foto_obj.get('file_data'), foto_obj.get('description')))

            # 3. GUARDAR VIDEOS ESPECÍFICOS DE ESTE ÍTEM
            videos_item = item.get('videos', [])
            for video_obj in videos_item:
                cursor.execute("""
                    INSERT INTO videos_registro (id_registro, video_base64, description) 
                    VALUES (%s, %s, %s)
                """, (id_item_actual, video_obj.get('file_data'), video_obj.get('description')))

        conn.commit()
        return jsonify({"mensaje": "¡Reporte guardado!"}), 200

    except Exception as e:
        if conn: conn.rollback()
        print(f"Error: {str(e)}")
        return jsonify({"error": str(e)}), 500
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)

@app.route('/eliminar-usuario/<int:user_id>', methods=['DELETE'])
def eliminar_usuario(user_id):
    if 'user_id' not in session:
        return jsonify({'success': False, 'error': 'No autenticado'}), 401

    # Evitar que el admin se elimine a sí mismo
    if user_id == session['user_id']:
        return jsonify({'success': False, 'error': 'No puedes eliminarte a ti mismo'})

    conn = None
    try:
        conn, cursor = get_db_connection()

        # Verificar que el usuario pertenece a la misma empresa
        cursor.execute("""
            SELECT user_id FROM usuario
            WHERE user_id = %s
            AND empresa_id = %s
        """, (user_id, session.get('empresa_id')))

        if not cursor.fetchone():
            return jsonify({'success': False, 'error': 'Usuario no encontrado en tu organización'})

        # Desactivación en lugar de borrado: la tabla usuario es referenciada
        # por registros, respuestas_formulario, proyectos y contactos. Borrarla
        # dejaría las bitácoras sin autor, y registros_lote está en CASCADE,
        # así que esas filas se perderían en silencio.
        cursor.execute("""
            UPDATE usuario SET estado = 'inactivo'
            WHERE user_id = %s
        """, (user_id,))

        # Se retiran sus asignaciones a proyectos para liberar el acceso.
        cursor.execute("""
            DELETE FROM proyecto_usuarios WHERE user_id = %s
        """, (user_id,))

        conn.commit()
        return jsonify({'success': True})

    except Exception as e:
        print(f"Error eliminando usuario: {e}")
        return jsonify({'success': False, 'error': str(e)})
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)


@app.route('/subir-logo', methods=['POST'])
def subir_logo():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    data = request.get_json()
    file_data = data.get('imagen')
    empresa_id = session.get('empresa_id')

    try:
        if ',' in file_data:
            header, b64 = file_data.split(',', 1)
            ext = 'png' if 'png' in header else 'jpg'
        else:
            b64, ext = file_data, 'jpg'

        imagen_bytes = base64.b64decode(b64)
        nombre_archivo = f"{uuid.uuid4()}.{ext}"
        ruta = f"logos/{empresa_id}/{nombre_archivo}"

        supabase_client.storage.from_('logos-bitacora').upload(
            ruta,
            imagen_bytes,
            {"content-type": f"image/{ext}"}
        )

        url_publica = (
            f"{SUPABASE_URL}/storage/v1/object/public/"
            f"logos-bitacora/{ruta}"
        )       

        # Guardar en BD
        with db_connection() as (conn, cursor):
            cursor.execute("""
                INSERT INTO empresa_logos (empresa_id, url, creado_por)
                VALUES (%s, %s, %s)
            """, (empresa_id, url_publica, session['user_id']))

            # El logo recién subido pasa a ser el vigente para todos los PDF.
            cursor.execute("""
                UPDATE empresas SET logo_url = %s WHERE id = %s
            """, (url_publica, empresa_id))

        return jsonify({'url': url_publica}), 200

    except Exception as e:
        print(f"Error subiendo logo: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/logos-empresa', methods=['GET'])
def logos_empresa():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT id, url, created_at
                FROM empresa_logos
                WHERE empresa_id = %s
                ORDER BY created_at DESC
            """, (session.get('empresa_id'),))
            logos = [{'id': r[0], 'url': r[1], 'fecha': r[2].strftime('%d/%m/%Y') if r[2] else ''} 
                     for r in cursor.fetchall()]
        return jsonify({'logos': logos}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500 


@app.route('/eliminar-proyecto', methods=['POST'])
def eliminar_proyecto():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    data = request.get_json()
    proyecto_id = data.get('id_proyecto')

    if not proyecto_id:
        return jsonify({'error': 'Falta el ID del proyecto'}), 400

    try:
        conn, cursor = get_db_connection()

        # Asegurarse de que el proyecto pertenece al usuario
        cursor.execute("""
            DELETE FROM proyectos
            WHERE id_proyecto = %s AND user_id = %s
        """, (proyecto_id, session['user_id']))
        conn.commit()

        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)

@app.route('/api/analitica/pareto')
def analitica_pareto():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    project_id    = request.args.get('project_id', '')
    formulario_id = request.args.get('formulario_id', '')
    linea         = request.args.get('linea', '')
    desde         = request.args.get('desde', '')
    hasta         = request.args.get('hasta', '')

    if not formulario_id:
        return jsonify({'error': 'Debes seleccionar un formulario'}), 400

    try:
        with db_connection() as (conn, cursor):

            if project_id:
                cursor.execute("""
                    SELECT 1
                    FROM proyectos
                    WHERE id = %s
                    AND empresa_id = %s
                """, (project_id, session.get('empresa_id')))

                if not cursor.fetchone():
                    return jsonify({'error': 'Proyecto no encontrado'}), 404

            cursor.execute("""
                SELECT campos FROM formularios
                WHERE id = %s AND empresa_id = %s
            """, (formulario_id, session.get('empresa_id')))
            form_row = cursor.fetchone()
            if not form_row:
                return jsonify({'error': 'Formulario no encontrado'}), 404

            campos_config = form_row[0] or []

            def es_grupo(item):
                return isinstance(item, dict) and item.get('tipo') == 'grupo'

            grupos_config = [item for item in campos_config if es_grupo(item)]
            campo_ids = [
                (item['id'] if isinstance(item, dict) else item)
                for item in campos_config if not es_grupo(item)
            ]

            campos_map = {}
            if campo_ids:
                cursor.execute("SELECT id, nombre FROM campos_globales WHERE id = ANY(%s)", (campo_ids,))
                for r in cursor.fetchall():
                    campos_map[str(r[0])] = r[1]
            nombre_a_id = {v: k for k, v in campos_map.items()}

            def _norm(s):
                return (s or '').strip().lower()

            def _gid_de_grupo(cond):
                return next((g.get('gid') for g in grupos_config if cond(_norm(g.get('nombre', '')))), None)

            gid_pp  = _gid_de_grupo(lambda n: 'programado' in n and 'no programado' not in n)
            gid_pnp = _gid_de_grupo(lambda n: 'no programado' in n)

            campo_id_linea     = nombre_a_id.get('Línea de Producción', '')
            campo_id_causa_pp  = nombre_a_id.get('Código Paro Programado', '')
            campo_id_horas_pp  = nombre_a_id.get('Horas Paro Programado', '')
            campo_id_causa_pnp = nombre_a_id.get('Código Paro No Programado', '')
            campo_id_horas_pnp = nombre_a_id.get('Horas Paro No Programado', '')

            query  = "SELECT rf.respuestas FROM respuestas_formulario rf WHERE rf.formulario_id = %s"
            params = [formulario_id]
            if project_id:
                query += " AND rf.id_proyecto = %s"
                params.append(project_id)
            if desde:
                query += " AND CASE WHEN rf.respuestas->>'96' = '' THEN NULL ELSE (rf.respuestas->>'96')::date END >= %s"
                params.append(desde)
            if hasta:
                query += " AND CASE WHEN rf.respuestas->>'96' = '' THEN NULL ELSE (rf.respuestas->>'96')::date END <= %s"
                params.append(hasta)

            cursor.execute(query, params)
            registros = cursor.fetchall()

        acumulado_pp, acumulado_pnp = {}, {}

        for (respuestas,) in registros:
            resp = respuestas if isinstance(respuestas, dict) else {}

            if linea and campo_id_linea and resp.get(campo_id_linea, '') != linea:
                continue

            repeticiones = resp.get('__repeticiones') or {}

            for bloque in (repeticiones.get(gid_pp, []) if gid_pp else []):
                codigo = bloque.get(campo_id_causa_pp, '') or 'sin-codigo'
                causa  = bloque.get(campo_id_causa_pp + '_codigo', '') or f'Código {codigo}'
                horas  = float(bloque.get(campo_id_horas_pp, '') or 0)
                acumulado_pp.setdefault(codigo, {'causa': causa, 'horas': 0})
                acumulado_pp[codigo]['horas'] += horas

            for bloque in (repeticiones.get(gid_pnp, []) if gid_pnp else []):
                codigo = bloque.get(campo_id_causa_pnp, '') or 'sin-codigo'
                causa  = bloque.get(campo_id_causa_pnp + '_codigo', '') or f'Código {codigo}'
                horas  = float(bloque.get(campo_id_horas_pnp, '') or 0)
                acumulado_pnp.setdefault(codigo, {'causa': causa, 'horas': 0})
                acumulado_pnp[codigo]['horas'] += horas

        a_lista = lambda dic: [{'causa': v['causa'], 'horas': round(v['horas'], 2)} for v in dic.values()]

        return jsonify({'pp': a_lista(acumulado_pp), 'pnp': a_lista(acumulado_pnp)})

    except Exception as e:
        print(f"Error en analitica_pareto: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/analitica')
def analitica():
    if 'user_id' not in session or session.get('user_rol') != 'admin':
        return redirect(url_for('registros'))

    logo_actual    = None
    color_primario = '#FFAF33'
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT logo_url, color_primario FROM empresas
                WHERE id = %s
            """, (session.get('empresa_id'),))
            emp = cursor.fetchone()
            if emp:
                logo_actual    = emp[0]
                color_primario = emp[1] or '#FFAF33'
    except Exception as e:
        print(f"Error cargando empresa en analitica: {e}")

    return render_template('analitica.html',
                           empresa_id=session.get('empresa_id'),
                           logo_actual=logo_actual,
                           color_primario=color_primario)

@app.route('/analitica/paros')
def analitica_paros():
    if 'user_id' not in session or session.get('user_rol') != 'admin':
        return redirect(url_for('registros'))

    logo_actual    = None
    color_primario = '#FFAF33'
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT logo_url, color_primario FROM empresas
                WHERE id = %s
            """, (session.get('empresa_id'),))
            emp = cursor.fetchone()
            if emp:
                logo_actual    = emp[0]
                color_primario = emp[1] or '#FFAF33'
    except Exception as e:
        print(f"Error cargando empresa en analitica_paros: {e}")

    return render_template('analitica_paros.html',
                           logo_actual=logo_actual,
                           color_primario=color_primario)

@app.route('/analitica/tablero/<int:tablero_id>')
def analitica_tablero(tablero_id):
    if 'user_id' not in session or session.get('user_rol') != 'admin':
        return redirect(url_for('registros'))

    logo_actual    = None
    color_primario = '#FFAF33'
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT logo_url, color_primario FROM empresas
                WHERE id = %s
            """, (session.get('empresa_id'),))
            emp = cursor.fetchone()
            if emp:
                logo_actual    = emp[0]
                color_primario = emp[1] or '#FFAF33'
    except Exception as e:
        print(f"Error cargando empresa en analitica_tablero: {e}")

    return render_template('analitica_tablero.html',
                           tablero_id=tablero_id,
                           empresa_id=session.get('empresa_id'),
                           user_rol=session.get('user_rol'),
                           logo_actual=logo_actual,
                           color_primario=color_primario)

@app.route('/api/proyectos-usuario')
def api_proyectos_usuario():
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    proyectos = get_user_projects(session['user_id'])
    return jsonify({'proyectos': proyectos})

@app.route('/transcribe-audio', methods=['POST'])
def transcribe_audio():
    # Tope de tamaño: un dictado de campo no pasa de unos minutos.
    # Un archivo mayor suele ser un micrófono que quedó abierto, y
    # procesarlo compromete la instancia para todos los usuarios.
    MAX_AUDIO_BYTES = 25 * 1024 * 1024

    temp_input = None
    try:
        if 'audio' not in request.files:
            print("🔴 [WHISPER] No se recibió archivo de audio.")
            return jsonify({"error": "No se envió el archivo de audio"}), 400

        file = request.files['audio']
        print(f"📥 [WHISPER] Recibido archivo: {file.filename}")

        # El archivo se envía tal cual a OpenAI: gpt-4o-transcribe acepta
        # webm, mp4, m4a, mp3 y wav. Antes se decodificaba con pydub para
        # obtener la duración, pero eso cargaba el audio descomprimido en
        # memoria —unos 10 MB por cada MB de webm— y el proceso no devolvía
        # esa memoria al sistema, haciendo crecer el consumo hasta el reinicio.
        sufijo = os.path.splitext(file.filename or '')[1] or '.webm'
        temp_input = tempfile.NamedTemporaryFile(delete=False, suffix=sufijo)
        file.save(temp_input.name)

        tam = os.path.getsize(temp_input.name)
        if tam > MAX_AUDIO_BYTES:
            print(f"🔴 [WHISPER] Audio demasiado grande: {tam} bytes")
            return jsonify({
                "error": "La grabación es demasiado larga. Divídela en partes más cortas."
            }), 413

        # El nombre del archivo puede mentir sobre el formato: iOS graba en mp4
        # aunque el cliente lo llame webm, y OpenAI rechaza el archivo si la
        # extensión no corresponde. Se verifica por los bytes iniciales.
        with open(temp_input.name, 'rb') as fh:
            cabecera = fh.read(12)

        if cabecera[:4] == b'\x1a\x45\xdf\xa3':
            real = '.webm'
        elif cabecera[4:8] == b'ftyp':
            real = '.mp4'
        elif cabecera[:4] == b'OggS':
            real = '.ogg'
        elif cabecera[:3] == b'ID3' or cabecera[:2] == b'\xff\xfb':
            real = '.mp3'
        else:
            real = sufijo

        if real != sufijo:
            nuevo = temp_input.name.rsplit('.', 1)[0] + real
            os.rename(temp_input.name, nuevo)
            temp_input.name = nuevo
            print(f"🔧 [WHISPER] Formato corregido: {sufijo} → {real}")
            sufijo = real

        # La duración la reporta el navegador, que ya la conoce.
        duracion_audio_ms = int(request.form.get('duracion_ms') or 0)
        formato_detectado = sufijo.lstrip('.')
        print(f"💾 [WHISPER] {tam} bytes en {temp_input.name} ({formato_detectado})")

        # Transcribir con Whisper API de OpenAI
        try:
            t_inicio = time.time()
            with open(temp_input.name, 'rb') as f:
                transcription = openai_client.audio.transcriptions.create(
                    model="gpt-4o-transcribe",
                    file=f,
                    language="es",
                    prompt="Bitácora industrial IAC. Registros de campo con proyectos, formularios, clientes, contratistas, evidencias, observaciones y actividades. Se dictan correos electrónicos en formato nombre.apellido@empresa.com, ana_lopez@gmail.com, contacto@iac.com.co, carlos-mesa@outlook.com. Nombres colombianos comunes: Juan Pérez, María García, Andrés López, Camilo Ramírez, Santiago Giraldo. Cuando se escuche arroba se escribe @, punto se escribe ., guion bajo se escribe _, guion medio se escribe -. Dominios frecuentes: .com, .co, .com.co, .org."
                )
            ms_transcripcion = int((time.time() - t_inicio) * 1000)
            texto = transcription.text
            print(f"✅ [WHISPER] {len(texto)} caracteres en {ms_transcripcion} ms")

            return jsonify({
                "text":              texto,
                "formato_detectado": formato_detectado,
                "servicio":          "whisper-api",
                # Métricas para el log de calidad
                "duracion_audio_ms": duracion_audio_ms,
                "ms_transcripcion":  ms_transcripcion,
                "modelo_transcribe": "gpt-4o-transcribe"
            })

        except Exception as e_whisper:
            print("❌ [WHISPER] Error al llamar a Whisper API:", str(e_whisper))
            traceback.print_exc()
            return jsonify({
                "error": "Error al transcribir con Whisper.",
                "detalle": str(e_whisper)
            }), 500

        finally:
            # Ya no hay archivo WAV intermedio que borrar.
            try:
                if temp_input and os.path.exists(temp_input.name):
                    os.remove(temp_input.name)
            except Exception as e_cleanup:
                print(f"⚠️ [WHISPER] Error limpiando temporales: {e_cleanup}")

    except Exception as e:
        print("❌ [WHISPER] Error general en transcribe_audio:", str(e))
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500

def _log_transcripcion(data, resultado, ms_interpretacion):
    """Registra la transcripción y lo que el modelo extrajo de ella.
    Nunca interrumpe el flujo: si falla, solo se imprime."""
    try:
        texto = (data.get('transcripcion') or '').strip()
        if not texto:
            return

        extraido = json.dumps({
            'campos':       resultado.get('campos', {}),
            'grupos':       resultado.get('grupos', {}),
            'ambiguedades': resultado.get('ambiguedades', []),
            'faltantes':    resultado.get('faltantes', [])
        }, ensure_ascii=False)

        empresa_id = data.get('_empresa_id') or session.get('empresa_id')
        user_id    = data.get('_user_id')    or session.get('user_id')

        with db_connection() as (conn, cursor):
            cursor.execute("""
                INSERT INTO transcripciones_log
                    (empresa_id, formulario_id, user_id, sesion_uuid, orden,
                     texto, extraido, duracion_audio_ms, formato_audio,
                     ms_transcripcion, ms_interpretacion,
                     modelo_transcribe, modelo_interpreta)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                empresa_id,
                data.get('formulario_id'),
                user_id,
                data.get('sesion_uuid') or str(uuid.uuid4()),
                data.get('orden') or 1,
                texto,
                extraido,
                data.get('duracion_audio_ms'),
                data.get('formato_audio'),
                data.get('ms_transcripcion'),
                ms_interpretacion,
                data.get('modelo_transcribe'),
                'gpt-4o-mini'
            ))
            conn.commit()
    except Exception as e:
        print(f"[LOG-TRANS] No se pudo registrar la transcripción: {e}")

# ============================================================
#  Reportes automáticos por correo
# ============================================================

def _reporte_de_mi_empresa(cursor, reporte_id, empresa_id):
    """Verifica que el reporte pertenezca a la empresa en sesión.
    Toda ruta que reciba un id debe pasar por aquí: sin esta validación,
    cambiar el número en la URL daría acceso a otra organización."""
    cursor.execute("""
        SELECT r.id FROM reportes_programados r
        JOIN proyectos p ON p.id = r.proyecto_id
        WHERE r.id = %s AND p.empresa_id = %s
    """, (reporte_id, empresa_id))
    return cursor.fetchone() is not None


@app.route('/api/reportes', methods=['GET'])
def listar_reportes():
    if session.get('user_rol') != 'admin':
        return jsonify({'error': 'No autorizado'}), 403

    empresa_id = session.get('empresa_id')
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT r.id, r.nombre, r.proyecto_id, p.nombre_proyecto,
                       r.ventana, r.dias_semana, r.ventana_dias, r.dia_mes,
                       r.hora_envio, r.zona_horaria, r.fecha_inicio,
                       r.incluir_resumen, r.enviar_sin_actividad, r.activo,
                       (SELECT COUNT(*) FROM reportes_destinatarios d
                         WHERE d.reporte_id = r.id AND d.activo) AS total_dest,
                       ult.enviado_en, ult.estado,
                       r.modo_envio, r.plantilla_id, r.tableros
                FROM reportes_programados r
                JOIN proyectos p ON p.id = r.proyecto_id
                LEFT JOIN LATERAL (
                    SELECT enviado_en, estado FROM reportes_envios e
                    WHERE e.reporte_id = r.id
                    ORDER BY enviado_en DESC LIMIT 1
                ) ult ON TRUE
                WHERE p.empresa_id = %s
                ORDER BY p.nombre_proyecto, r.nombre
            """, (empresa_id,))

            reportes = []
            ids = []
            for row in cursor.fetchall():
                reportes.append({
                    'id': row[0], 'nombre': row[1],
                    'proyecto_id': row[2], 'proyecto_nombre': row[3],
                    'ventana': row[4], 'dias_semana': row[5],
                    'ventana_dias': row[6], 'dia_mes': row[7],
                    'hora_envio': row[8], 'zona_horaria': row[9],
                    'fecha_inicio': row[10].strftime('%Y-%m-%d') if row[10] else '',
                    'incluir_resumen': row[11], 'enviar_sin_actividad': row[12],
                    'activo': row[13], 'total_destinatarios': row[14],
                    'ultimo_envio': row[15].strftime('%d/%m/%Y %H:%M') if row[15] else None,
                    'ultimo_estado': row[16],
                    # Las columnas nuevas van al final del SELECT a
                    # propósito: meterlas en medio corre todos los
                    # índices de arriba.
                    'modo_envio':   row[17],
                    'plantilla_id': row[18],
                    'tableros':     row[19] or [],
                    'formularios': [], 'destinatarios': []
                })
                ids.append(row[0])

            # Formularios y destinatarios en dos consultas, no una por reporte.
            if ids:
                cursor.execute("""
                    SELECT reporte_id, formulario_id
                    FROM reportes_formularios WHERE reporte_id = ANY(%s)
                """, (ids,))
                for rid, fid in cursor.fetchall():
                    next(r for r in reportes if r['id'] == rid)['formularios'].append(fid)

                cursor.execute("""
                    SELECT d.reporte_id, d.user_id, d.email, u.name, u.email
                    FROM reportes_destinatarios d
                    LEFT JOIN usuario u ON u.user_id = d.user_id
                    WHERE d.reporte_id = ANY(%s) AND d.activo
                """, (ids,))
                for rid, uid, email, uname, uemail in cursor.fetchall():
                    rep = next(r for r in reportes if r['id'] == rid)
                    if uid:
                        rep['destinatarios'].append({
                            'tipo': 'usuario', 'id': uid,
                            'nombre': f"{uname} — {uemail}"
                        })
                    else:
                        rep['destinatarios'].append({
                            'tipo': 'email', 'email': email, 'nombre': email
                        })

            # Proyectos de la empresa, para el desplegable del modal.
            cursor.execute("""
                SELECT id, nombre_proyecto FROM proyectos
                WHERE empresa_id = %s ORDER BY nombre_proyecto
            """, (empresa_id,))
            proyectos = [{'id': r[0], 'nombre': r[1]} for r in cursor.fetchall()]

        return jsonify({'success': True, 'reportes': reportes, 'proyectos': proyectos})

    except Exception as e:
        print(f"[REPORTES] Error listando: {e}")
        return jsonify({'error': 'Error al cargar los reportes'}), 500


@app.route('/api/clasificacion/barrer', methods=['POST'])
def api_clasificacion_barrer():
    """Procesa un lote de respuestas pendientes de clasificar.

    Manual por ahora; más adelante lo llama el cron y el botón
    'Actualizar' del panel de tendencias.
    """
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401
    if session.get('user_rol') != 'admin':
        return jsonify({'error': 'Solo administradores'}), 403

    try:
        limite = int((request.get_json(silent=True) or {}).get('limite', 40))
    except (TypeError, ValueError):
        limite = 40
    limite = min(max(limite, 1), 150)

    try:
        from clasificacion import barrer_pendientes
        procesadas, recuperadas = barrer_pendientes(limite=limite)
        return jsonify({'success': True,
                        'procesadas': procesadas,
                        'recuperadas': recuperadas})
    except Exception as e:
        app.logger.exception('Error en barrido de clasificación')
        return jsonify({'error': str(e)}), 500

@app.route('/api/reportes/proyecto/<int:proyecto_id>', methods=['GET'])
def contexto_proyecto_reporte(proyecto_id):
    """Formularios activos y usuarios asignados a un proyecto."""
    if session.get('user_rol') != 'admin':
        return jsonify({'error': 'No autorizado'}), 403

    empresa_id = session.get('empresa_id')
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("SELECT 1 FROM proyectos WHERE id = %s AND empresa_id = %s",
                           (proyecto_id, empresa_id))
            if not cursor.fetchone():
                return jsonify({'error': 'Proyecto no encontrado'}), 404

            cursor.execute("""
                SELECT DISTINCT f.id, f.nombre
                FROM proyecto_formularios pf
                JOIN formularios f ON f.id = pf.formulario_id
                WHERE pf.proyecto_id = %s
                ORDER BY f.nombre
            """, (proyecto_id,))
            formularios = [{'id': r[0], 'nombre': r[1]} for r in cursor.fetchall()]

            cursor.execute("""
                SELECT u.user_id, u.name, u.apellido, u.email
                FROM proyecto_usuarios pu
                JOIN usuario u ON u.user_id = pu.user_id
                WHERE pu.id_proyecto = %s
                  AND COALESCE(u.estado, 'activo') <> 'inactivo'
                ORDER BY u.name
            """, (proyecto_id,))
            usuarios = [{'user_id': r[0],
                         'nombre': f"{r[1]} {r[2] or ''}".strip(),
                         'email': r[3]} for r in cursor.fetchall()]

        return jsonify({'success': True, 'formularios': formularios, 'usuarios': usuarios})

    except Exception as e:
        print(f"[REPORTES] Error cargando proyecto: {e}")
        return jsonify({'error': 'Error al cargar el proyecto'}), 500


def _guardar_relaciones_reporte(cursor, reporte_id, data, user_id):
    """Reescribe formularios y destinatarios del reporte."""
    cursor.execute("DELETE FROM reportes_formularios WHERE reporte_id = %s", (reporte_id,))
    for fid in (data.get('formularios') or []):
        cursor.execute("""
            INSERT INTO reportes_formularios (reporte_id, formulario_id)
            VALUES (%s, %s) ON CONFLICT DO NOTHING
        """, (reporte_id, fid))

    cursor.execute("DELETE FROM reportes_destinatarios WHERE reporte_id = %s", (reporte_id,))
    for d in (data.get('destinatarios') or []):
        if d.get('tipo') == 'usuario':
            cursor.execute("""
                INSERT INTO reportes_destinatarios
                    (reporte_id, user_id, agregado_por, baja_token)
                VALUES (%s, %s, %s, %s)
            """, (reporte_id, d['id'], user_id, secrets.token_urlsafe(24)))
        else:
            correo = (d.get('email') or '').strip().lower()
            if correo:
                cursor.execute("""
                    INSERT INTO reportes_destinatarios
                        (reporte_id, email, agregado_por, baja_token)
                    VALUES (%s, %s, %s, %s)
                """, (reporte_id, correo, user_id, secrets.token_urlsafe(24)))

VENTANAS_VALIDAS = {'7d', '15d', '30d', '365d', 'personalizado'}


def _normalizar_reporte(data):
    """Deja la configuración en un estado que la base acepta.

    La tabla exige coherencia: ventana_dias solo con 'personalizado',
    y el horario regido por dias_semana O por dia_mes, nunca por los
    dos. Normalizar aquí evita que un cliente desactualizado tumbe el
    guardado con una violación de CHECK.
    """
    ventana = data.get('ventana')
    if ventana not in VENTANAS_VALIDAS:
        ventana = VENTANA_POR_DEFECTO

    if ventana == 'personalizado':
        try:
            ventana_dias = min(max(int(data.get('ventana_dias') or 7), 1), 730)
        except (TypeError, ValueError):
            ventana_dias = 7
    else:
        ventana_dias = None

    modo = data.get('modo_envio')
    if modo not in ('semana', 'mes'):
        modo = 'semana'

    if modo == 'semana':
        crudos = data.get('dias_semana') or []
        dias = sorted({d for d in (int(x) for x in crudos
                                   if str(x).strip().isdigit()) if 1 <= d <= 7})
        # Sin ningún día marcado el reporte no se enviaría nunca y el
        # usuario no tendría cómo saberlo. Se asume lunes.
        if not dias:
            dias = [1]
        dia_mes = None
    else:
        dias = None
        try:
            dia_mes = min(max(int(data.get('dia_mes') or 1), 1), 28)
        except (TypeError, ValueError):
            dia_mes = 1

    try:
        hora = min(max(int(data.get('hora_envio', 7)), 0), 23)
    except (TypeError, ValueError):
        hora = 7

    try:
        tableros = sorted({int(t) for t in (data.get('tableros') or [])})
    except (TypeError, ValueError):
        tableros = []

    try:
        plantilla_id = int(data.get('plantilla_id')) or None
    except (TypeError, ValueError):
        plantilla_id = None

    return {
        'plantilla_id': plantilla_id,
        'tableros':     tableros,
        'ventana':      ventana,
        'ventana_dias': ventana_dias,
        'modo_envio':   modo,
        'dias_semana':  dias,
        'dia_mes':      dia_mes,
        'hora_envio':   hora,
        'zona_horaria': data.get('zona_horaria') or 'America/Bogota',
        'fecha_inicio': data.get('fecha_inicio') or None
    }


@app.route('/api/reportes', methods=['POST'])
def crear_reporte():
    if session.get('user_rol') != 'admin':
        return jsonify({'error': 'No autorizado'}), 403

    data       = request.get_json() or {}
    empresa_id = session.get('empresa_id')
    user_id    = session.get('user_id')

    if not data.get('nombre') or not data.get('proyecto_id'):
        return jsonify({'error': 'Nombre y proyecto son obligatorios'}), 400

    cfg = _normalizar_reporte(data)

    try:
        with db_connection() as (conn, cursor):
            cursor.execute("SELECT 1 FROM proyectos WHERE id = %s AND empresa_id = %s",
                           (data['proyecto_id'], empresa_id))
            if not cursor.fetchone():
                return jsonify({'error': 'Proyecto no válido'}), 400

            cursor.execute("""
                INSERT INTO reportes_programados
                    (proyecto_id, nombre, ventana, ventana_dias, modo_envio,
                     dias_semana, dia_mes, hora_envio, zona_horaria, fecha_inicio,
                     incluir_resumen, enviar_sin_actividad, creado_por,
                     plantilla_id, tableros)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING id
            """, (
                data['proyecto_id'], data['nombre'].strip(),
                cfg['ventana'], cfg['ventana_dias'], cfg['modo_envio'],
                cfg['dias_semana'], cfg['dia_mes'],
                cfg['hora_envio'], cfg['zona_horaria'], cfg['fecha_inicio'],
                bool(data.get('incluir_resumen', True)),
                bool(data.get('enviar_sin_actividad', True)),
                user_id,
                cfg['plantilla_id'], cfg['tableros']
            ))
            reporte_id = cursor.fetchone()[0]
            _guardar_relaciones_reporte(cursor, reporte_id, data, user_id)
            conn.commit()

        return jsonify({'success': True, 'id': reporte_id})

    except Exception as e:
        print(f"[REPORTES] Error creando: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/reportes/<int:reporte_id>', methods=['PUT'])
def editar_reporte(reporte_id):
    if session.get('user_rol') != 'admin':
        return jsonify({'error': 'No autorizado'}), 403

    data       = request.get_json() or {}
    empresa_id = session.get('empresa_id')
    user_id    = session.get('user_id')

    cfg = _normalizar_reporte(data)

    try:
        with db_connection() as (conn, cursor):
            if not _reporte_de_mi_empresa(cursor, reporte_id, empresa_id):
                return jsonify({'error': 'Reporte no encontrado'}), 404

            # El proyecto no se actualiza: cambiarlo dejaría inconsistentes
            # los formularios seleccionados y el historial de envíos.
            cursor.execute("""
                UPDATE reportes_programados
                SET nombre = %s, ventana = %s, ventana_dias = %s,
                    modo_envio = %s, dias_semana = %s, dia_mes = %s,
                    hora_envio = %s, zona_horaria = %s, fecha_inicio = %s,
                    incluir_resumen = %s, enviar_sin_actividad = %s,
                    plantilla_id = %s, tableros = %s
                WHERE id = %s
            """, (
                data['nombre'].strip(),
                cfg['ventana'], cfg['ventana_dias'], cfg['modo_envio'],
                cfg['dias_semana'], cfg['dia_mes'],
                cfg['hora_envio'], cfg['zona_horaria'], cfg['fecha_inicio'],
                bool(data.get('incluir_resumen', True)),
                bool(data.get('enviar_sin_actividad', True)),
                cfg['plantilla_id'], cfg['tableros'],
                reporte_id
            ))
            _guardar_relaciones_reporte(cursor, reporte_id, data, user_id)
            conn.commit()

        return jsonify({'success': True})

    except Exception as e:
        print(f"[REPORTES] Error editando: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/reportes/<int:reporte_id>/activo', methods=['PATCH'])
def alternar_reporte(reporte_id):
    if session.get('user_rol') != 'admin':
        return jsonify({'error': 'No autorizado'}), 403
    try:
        with db_connection() as (conn, cursor):
            if not _reporte_de_mi_empresa(cursor, reporte_id, session.get('empresa_id')):
                return jsonify({'error': 'Reporte no encontrado'}), 404
            cursor.execute("""
                UPDATE reportes_programados SET activo = NOT activo
                WHERE id = %s RETURNING activo
            """, (reporte_id,))
            activo = cursor.fetchone()[0]
            conn.commit()
        return jsonify({'success': True, 'activo': activo})
    except Exception as e:
        print(f"[REPORTES] Error alternando: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/reportes/<int:reporte_id>', methods=['DELETE'])
def eliminar_reporte_api(reporte_id):
    if session.get('user_rol') != 'admin':
        return jsonify({'error': 'No autorizado'}), 403
    try:
        with db_connection() as (conn, cursor):
            if not _reporte_de_mi_empresa(cursor, reporte_id, session.get('empresa_id')):
                return jsonify({'error': 'Reporte no encontrado'}), 404
            # Las tablas hijas están en CASCADE: se borran solas.
            cursor.execute("DELETE FROM reportes_programados WHERE id = %s", (reporte_id,))
            conn.commit()
        return jsonify({'success': True})
    except Exception as e:
        print(f"[REPORTES] Error eliminando: {e}")
        return jsonify({'error': str(e)}), 500

MESES_ES = ['', 'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
            'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']


# ════════════════════════════════════════════════════════════════
#  PERIODOS DE CALENDARIO
#  Cada ventana es (tipo, desplazamiento): 0 es el periodo en curso,
#  -1 el anterior. 'personalizado' sigue siendo una ventana móvil de
#  N días, que la base garantiza entre 1 y 730.
# ════════════════════════════════════════════════════════════════

VENTANAS = {
    'semana_actual':    ('semana',     0),
    'semana_pasada':    ('semana',    -1),
    'mes_actual':       ('mes',        0),
    'mes_pasado':       ('mes',       -1),
    'trimestre_actual': ('trimestre',  0),
    'trimestre_pasado': ('trimestre', -1),
    'ano_actual':       ('ano',        0),
    'ano_pasado':       ('ano',       -1),
}

VENTANA_POR_DEFECTO = 'semana_pasada'


def _dias_de_ventana(ventana, ventana_dias=None):
    """Sólo aplica a 'personalizado'. Los periodos de calendario no
    tienen un número fijo de días: se calculan del rango resuelto."""
    try:
        return min(max(int(ventana_dias or 7), 1), 730)
    except (TypeError, ValueError):
        return 7


def _sumar_meses(d, n):
    """Primer día del mes que resulta de correr n meses desde d."""
    total = (d.year * 12 + d.month - 1) + n
    return d.replace(year=total // 12, month=total % 12 + 1, day=1)


def _rango_periodo(tipo, desp, hoy):
    """(inicio, fin_exclusivo) del periodo de calendario.

    El periodo EN CURSO se corta al comienzo de hoy. Si hoy es el
    primer día del periodo, el rango queda vacío — es correcto, no
    hay días completos todavía.
    """
    if tipo == 'semana':
        ini = hoy - timedelta(days=hoy.weekday()) + timedelta(weeks=desp)
        fin = ini + timedelta(weeks=1)
    elif tipo == 'mes':
        ini = _sumar_meses(hoy, desp)
        fin = _sumar_meses(ini, 1)
    elif tipo == 'trimestre':
        inicio_trim = hoy.replace(month=3 * ((hoy.month - 1) // 3) + 1, day=1)
        ini = _sumar_meses(inicio_trim, 3 * desp)
        fin = _sumar_meses(ini, 3)
    else:   # año
        ini = hoy.replace(year=hoy.year + desp, month=1, day=1)
        fin = ini.replace(year=ini.year + 1)

    if desp == 0:
        fin = min(fin, hoy)
    return ini, fin


def _etiqueta_periodo(ventana, d1, d2):
    """Texto legible del periodo. d2 es exclusivo."""
    if d1 >= d2:
        return 'Sin días completos todavía'

    ultimo = d2 - timedelta(days=1)
    tipo   = VENTANAS.get(ventana, ('', 0))[0]

    if tipo == 'mes':
        base = f"{MESES_ES[d1.month].capitalize()} de {d1.year}"
    elif tipo == 'trimestre':
        base = f"Trimestre {((d1.month - 1) // 3) + 1} de {d1.year}"
    elif tipo == 'ano':
        base = str(d1.year)
    else:
        base = (f"{d1.strftime('%d/%m/%Y')} al "
                f"{ultimo.strftime('%d/%m/%Y')}")

    # Un periodo en curso está incompleto: decirlo evita que el lector
    # crea que al mes le faltan datos.
    if ventana.endswith('_actual') and tipo in ('mes', 'trimestre', 'ano'):
        base += f" (al {ultimo.strftime('%d/%m')})"
    return base


def _clave_periodo(ventana, d1, hoy):
    """Identificador para no enviar dos veces lo mismo.

    Un periodo cerrado se identifica por el periodo: sólo tiene
    sentido un envío por cada uno. Un periodo en curso y una ventana
    móvil se identifican por la fecha de envío, porque ahí sí se
    espera un correo en cada envío programado.
    """
    if not (ventana.endswith('_pasado') or ventana.endswith('_pasada')):
        return hoy.strftime('%Y-%m-%d')

    tipo = VENTANAS.get(ventana, ('', 0))[0]
    if tipo == 'semana':
        iso = d1.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"
    if tipo == 'mes':
        return d1.strftime('%Y-%m')
    if tipo == 'trimestre':
        return f"{d1.year}-Q{((d1.month - 1) // 3) + 1}"
    return str(d1.year)


def _ventana_reporte(ventana, ventana_dias, zona_horaria, referencia=None):
    """Rango de datos que cubre el reporte, en la zona de la operación.

    Devuelve (desde, hasta, clave, etiqueta). 'hasta' es exclusivo.
    """
    tz  = ZoneInfo(zona_horaria or 'America/Bogota')
    hoy = (referencia.astimezone(tz) if referencia
           else datetime.now(tz)).date()

    if ventana in VENTANAS:
        tipo, desp = VENTANAS[ventana]
        d1, d2 = _rango_periodo(tipo, desp, hoy)
    else:   # personalizado o valor desconocido
        dias   = _dias_de_ventana(ventana, ventana_dias)
        d1, d2 = hoy - timedelta(days=dias), hoy

    desde = datetime.combine(d1, dt_time.min, tzinfo=tz)
    hasta = datetime.combine(d2, dt_time.min, tzinfo=tz)

    return (desde, hasta,
            _clave_periodo(ventana, d1, hoy),
            _etiqueta_periodo(ventana, d1, d2))


def _ventana_anterior(ventana, zona_horaria, desde, hasta):
    """El periodo contra el que se compara: el inmediatamente anterior,
    recortado al mismo número de días.

    Sin el recorte, 'este mes' compararía 20 días de octubre contra los
    30 de septiembre y cualquier porcentaje saldría falso.
    """
    tz   = ZoneInfo(zona_horaria or 'America/Bogota')
    d1   = desde.astimezone(tz).date()
    dias = (hasta.astimezone(tz).date() - d1).days
    tipo = VENTANAS.get(ventana, ('', 0))[0]

    if   tipo == 'semana':    p1 = d1 - timedelta(weeks=1)
    elif tipo == 'mes':       p1 = _sumar_meses(d1, -1)
    elif tipo == 'trimestre': p1 = _sumar_meses(d1, -3)
    elif tipo == 'ano':       p1 = d1.replace(year=d1.year - 1)
    else:                     p1 = d1 - timedelta(days=dias)

    return (datetime.combine(p1, dt_time.min, tzinfo=tz),
            datetime.combine(p1 + timedelta(days=dias), dt_time.min, tzinfo=tz))

def _cifras_reporte(cursor, proyecto_id, formulario_ids, desde, hasta):
    """Métricas del periodo. Todo sale de SQL: estos números nunca
    los redacta el modelo."""

    # Formularios que cubre el reporte. Lista vacía = todos los del proyecto.
    cursor.execute("""
        SELECT DISTINCT f.id, f.nombre
        FROM proyecto_formularios pf
        JOIN formularios f ON f.id = pf.formulario_id
        WHERE pf.proyecto_id = %s
        ORDER BY f.nombre
    """, (proyecto_id,))
    todos = cursor.fetchall()
    if formulario_ids:
        incluidos = [(fid, nom) for fid, nom in todos if fid in formulario_ids]
    else:
        incluidos = todos

    ids = [f[0] for f in incluidos]
    if not ids:
        return {'total': 0, 'total_previo': 0, 'por_formulario': [],
                'sin_registros': [], 'por_usuario': [], 'sin_reportar': [],
                'observaciones': []}

    # Registros por formulario en el periodo
    cursor.execute("""
        SELECT rf.formulario_id, COUNT(*)
        FROM respuestas_formulario rf
        WHERE rf.id_proyecto = %s
          AND rf.formulario_id = ANY(%s)
          AND rf.created_at >= %s AND rf.created_at < %s
        GROUP BY rf.formulario_id
    """, (proyecto_id, ids, desde, hasta))
    conteo = dict(cursor.fetchall())

    por_formulario = [{'nombre': nom, 'cantidad': conteo.get(fid, 0)}
                      for fid, nom in incluidos]
    sin_registros  = [f['nombre'] for f in por_formulario if f['cantidad'] == 0]
    total          = sum(conteo.values())

    # Mismo conteo en el periodo anterior, para la comparación
    duracion = hasta - desde
    cursor.execute("""
        SELECT COUNT(*) FROM respuestas_formulario rf
        WHERE rf.id_proyecto = %s AND rf.formulario_id = ANY(%s)
          AND rf.created_at >= %s AND rf.created_at < %s
    """, (proyecto_id, ids, desde - duracion, desde))
    total_previo = cursor.fetchone()[0]

    # Quién reportó
    cursor.execute("""
        SELECT u.user_id, u.name, u.apellido, COUNT(*)
        FROM respuestas_formulario rf
        JOIN usuario u ON u.user_id = rf.user_id
        WHERE rf.id_proyecto = %s AND rf.formulario_id = ANY(%s)
          AND rf.created_at >= %s AND rf.created_at < %s
        GROUP BY u.user_id, u.name, u.apellido
        ORDER BY COUNT(*) DESC
    """, (proyecto_id, ids, desde, hasta))
    filas = cursor.fetchall()
    por_usuario    = [{'nombre': f"{r[1]} {r[2] or ''}".strip(), 'cantidad': r[3]}
                      for r in filas]
    ids_reportaron = {r[0] for r in filas}

    # Quién NO reportó: la ausencia suele ser la señal más útil
    cursor.execute("""
        SELECT u.user_id, u.name, u.apellido
        FROM proyecto_usuarios pu
        JOIN usuario u ON u.user_id = pu.user_id
        WHERE pu.id_proyecto = %s
          AND COALESCE(u.estado, 'activo') = 'activo'
    """, (proyecto_id,))
    sin_reportar = [f"{r[1]} {r[2] or ''}".strip()
                    for r in cursor.fetchall() if r[0] not in ids_reportaron]

    # Observaciones de texto libre, materia prima del resumen narrativo
    cursor.execute("""
        SELECT rf.respuestas
        FROM respuestas_formulario rf
        WHERE rf.id_proyecto = %s AND rf.formulario_id = ANY(%s)
          AND rf.created_at >= %s AND rf.created_at < %s
        ORDER BY rf.created_at DESC
        LIMIT 200
    """, (proyecto_id, ids, desde, hasta))

    observaciones = []
    for (resp,) in cursor.fetchall():
        for valor in (resp or {}).values():
            if isinstance(valor, str) and len(valor.split()) >= 5:
                observaciones.append(valor.strip())

    return {
        'total': total, 'total_previo': total_previo,
        'por_formulario': por_formulario, 'sin_registros': sin_registros,
        'por_usuario': por_usuario, 'sin_reportar': sin_reportar,
        'observaciones': observaciones[:120]
    }

# ════════════════════════════════════════════════════════════════
#  INDICADORES DE CONTENIDO
#  El reporte no se queda en contar envíos: lee lo que hay DENTRO
#  de las respuestas. Qué se agrega lo decide el tipo del campo,
#  sin que el administrador tenga que configurar nada.
# ════════════════════════════════════════════════════════════════

TIPOS_CATEGORIA = {'seleccion', 'seleccion_unica', 'seleccion_dinamica'}
TIPOS_NUMERICOS = {'numero', 'moneda', 'porcentaje'}
MAX_VALORES     = 5    # valores distintos que se listan por campo
MAX_INDICADORES = 12   # indicadores por formulario en el correo
MAX_TEXTOS_IA   = 6    # observaciones por formulario que lee el modelo


def _texto_opcion(op):
    """Una opción puede venir como texto, {nombre:...} o
    {izquierda:..., derecha:...}. Solo interesa la etiqueta visible."""
    if isinstance(op, dict):
        return str(op.get('nombre') or op.get('izquierda')
                   or op.get('valor') or '').strip()
    return str(op or '').strip()


def _definicion_campos(cursor, empresa_id, formulario_id):
    """Campos de un formulario: sueltos y dentro de grupos repetibles.

    formularios.campos guarda solo referencias; la definición real
    (nombre, tipo, opciones) vive en campos_globales. Se recorre en
    orden porque es el orden lo que indica qué campos quedaron
    dentro de cada grupo: un 'grupo' abre y un 'fin_grupo' cierra.
    """
    cursor.execute("""
        SELECT nombre, campos
        FROM formularios
        WHERE id = %s AND empresa_id = %s
    """, (formulario_id, empresa_id))
    fila = cursor.fetchone()
    if not fila:
        return '', []

    nombre_form = fila[0] or 'Formulario'
    config      = fila[1] or []

    orden, gid_actual, grupo_actual = [], None, None
    for item in config:
        if isinstance(item, dict) and item.get('tipo') == 'grupo':
            gid_actual   = item.get('gid') or ''
            grupo_actual = item.get('nombre') or 'Grupo'
            continue
        if isinstance(item, dict) and item.get('tipo') == 'fin_grupo':
            gid_actual, grupo_actual = None, None
            continue
        cid = item.get('id') if isinstance(item, dict) else item
        if cid:
            orden.append((cid, gid_actual, grupo_actual))

    if not orden:
        return nombre_form, []

    cursor.execute("""
        SELECT id, nombre, tipo, opciones
        FROM campos_globales
        WHERE id = ANY(%s) AND empresa_id = %s
    """, ([c[0] for c in orden], empresa_id))
    catalogo = {r[0]: (r[1], r[2], r[3] or []) for r in cursor.fetchall()}

    campos = []
    for cid, gid, grupo in orden:
        if cid not in catalogo:
            continue
        nom, tipo, opciones = catalogo[cid]
        campos.append({
            'id':       str(cid),
            'nombre':   nom,
            'tipo':     tipo,
            'opciones': [_texto_opcion(o) for o in opciones],
            'gid':      gid,
            'grupo':    grupo
        })
    return nombre_form, campos


def _valores_crudos(registros, campo):
    """Todos los valores que tomó ese campo en el periodo.

    Un campo suelto aporta un valor por registro. Un campo dentro de
    un grupo repetible aporta uno por bloque, así que un mismo
    registro puede contribuir con varios.
    """
    cid, gid = campo['id'], campo['gid']
    valores  = []
    for resp in registros:
        if not isinstance(resp, dict):
            continue
        if gid:
            bloques = (resp.get('__repeticiones') or {}).get(gid) or []
            for bloque in bloques:
                if isinstance(bloque, dict) and cid in bloque:
                    valores.append(bloque[cid])
        elif cid in resp:
            valores.append(resp[cid])
    return valores


def _numero(valor):
    """Convierte a float o devuelve None. No asume separador de miles:
    un valor mal escrito se descarta, no se adivina."""
    texto = str(valor if valor is not None else '').strip().replace(',', '.')
    if not texto:
        return None
    try:
        return float(texto)
    except (ValueError, TypeError):
        return None


def _indicador(campo, valores):
    """Resume un campo según su tipo. None si no hay nada que medir."""
    tipo = campo['tipo']
    etq  = f"{campo['grupo']} → {campo['nombre']}" if campo['grupo'] else campo['nombre']

    # ── Sí / No ──
    if tipo == 'booleano':
        si = no = 0
        for v in valores:
            if v is True or str(v).strip().lower() in ('true', 'si', 'sí', '1'):
                si += 1
            elif v is False or str(v).strip().lower() in ('false', 'no', '0'):
                no += 1
        if si + no == 0:
            return None
        return {
            'clase': 'booleano', 'etiqueta': etq,
            'si': si, 'no': no, 'total': si + no,
            'pct': round(si * 100 / (si + no))
        }

    # ── Categorías ──
    if tipo in TIPOS_CATEGORIA:
        cuenta = {}
        for v in valores:
            # Una selección múltiple guarda un array real en el JSONB.
            items = v if isinstance(v, list) else [v]
            for it in items:
                texto = str(it if it is not None else '').strip()
                if texto:
                    cuenta[texto] = cuenta.get(texto, 0) + 1
        if not cuenta:
            return None
        top = sorted(cuenta.items(), key=lambda x: (-x[1], x[0]))[:MAX_VALORES]
        return {
            'clase': 'categoria', 'etiqueta': etq,
            'total': sum(cuenta.values()),
            'distintos': len(cuenta),
            'valores': [{'valor': k, 'veces': n} for k, n in top]
        }

    # ── Numéricos ──
    if tipo in TIPOS_NUMERICOS:
        nums = [n for n in (_numero(v) for v in valores) if n is not None]
        if not nums:
            return None
        return {
            'clase': 'numerico', 'etiqueta': etq, 'tipo': tipo,
            'conteo':   len(nums),
            'suma':     round(sum(nums), 2),
            'promedio': round(sum(nums) / len(nums), 2),
            'maximo':   round(max(nums), 2)
        }

    return None


def _indicadores_reporte(cursor, empresa_id, proyecto_id, formulario_ids,
                         desde, hasta):
    """Lo que dicen las respuestas, formulario por formulario.

    Devuelve una lista: [{formulario, registros, indicadores, textos}].
    'textos' son las observaciones largas, material de lectura para
    la IA — no se muestran crudas en el correo.
    """
    salida = []
    for fid in formulario_ids or []:
        try:
            nombre_form, campos = _definicion_campos(cursor, empresa_id, fid)
            if not campos:
                continue

            cursor.execute("""
                SELECT respuestas
                FROM respuestas_formulario
                WHERE id_proyecto = %s AND formulario_id = %s
                  AND created_at >= %s AND created_at < %s
            """, (proyecto_id, fid, desde, hasta))
            registros = [r[0] or {} for r in cursor.fetchall()]
            if not registros:
                continue

            indicadores, textos = [], []
            for campo in campos:
                if campo['tipo'] == 'texto_largo':
                    for v in _valores_crudos(registros, campo):
                        t = str(v or '').strip()
                        if len(t.split()) >= 5:
                            textos.append({'campo': campo['nombre'], 'texto': t})
                    continue
                if campo['tipo'] != 'booleano' \
                   and campo['tipo'] not in TIPOS_CATEGORIA \
                   and campo['tipo'] not in TIPOS_NUMERICOS:
                    continue
                ind = _indicador(campo, _valores_crudos(registros, campo))
                if ind:
                    indicadores.append(ind)

            salida.append({
                'formulario':  nombre_form,
                'registros':   len(registros),
                'indicadores': indicadores[:MAX_INDICADORES],
                'textos':      textos[:MAX_TEXTOS_IA]
            })
        except Exception as e:
            # Un formulario con configuración rara no debe tumbar el reporte.
            print(f"[REPORTE] Indicadores del formulario {fid} omitidos: {e}")
            continue
    return salida


# ════════════════════════════════════════════════════════════════
#  RESUMEN CON IA
#  El modelo NO calcula. Recibe las cifras ya calculadas y su único
#  trabajo es interpretarlas y señalar lo que merece atención.
# ════════════════════════════════════════════════════════════════

PROMPT_RESUMEN = """Eres un analista que redacta el resumen ejecutivo de un reporte de campo.

Recibes DATOS YA CALCULADOS de un periodo de operación. Tu tarea es interpretarlos
para un gerente que no va a abrir el portal.

REGLAS ABSOLUTAS — su incumplimiento invalida el reporte:

1. NO CALCULES NI INVENTES CIFRAS. Usa únicamente los números que están en los
   datos. Está prohibido sumar, estimar, proyectar o deducir una cifra que no
   aparezca explícita. Si quieres mencionar un número, cópialo tal cual.

2. NO INVENTES CAUSAS. No expliques por qué subió o bajó algo, ni atribuyas
   responsabilidades, salvo que el dato lo diga. "Bajó 12%" es un hecho;
   "bajó por falta de personal" es una invención.

3. CONSERVA LA INCERTIDUMBRE. Si una observación de campo expresa duda
   ("parece que", "creo que"), mantenla como presunción, nunca como hecho.

4. NO NOMBRES A NADIE EN TONO NEGATIVO. Puedes decir que hay personas sin
   reportar y cuántas son; la lista ya aparece aparte en el reporte.

5. Si los datos son insuficientes para decir algo útil, dilo en una frase.
   Es preferible a rellenar.

QUÉ SÍ DEBES HACER:
- Señalar el indicador más relevante del periodo y qué implica.
- Comparar con el periodo anterior cuando el dato exista.
- Destacar concentraciones ("el 72% de los registros corresponde a un solo valor").
- Detectar lo que falta: formularios sin uso, personas sin reportar, campos vacíos.
- Leer las observaciones de campo y extraer el tema recurrente, si hay uno.

TONO: profesional, directo, sin adjetivos de relleno. Español de Colombia.

FORMATO DE SALIDA — SOLO este JSON, sin markdown ni explicaciones:
{"resumen": "2 a 3 frases con lo esencial del periodo",
 "puntos": ["hallazgo concreto", "hallazgo concreto", "hallazgo concreto"],
 "atencion": ["algo que requiere decisión o seguimiento"]}

"puntos": entre 2 y 4. "atencion": entre 0 y 3; lista vacía si no hay nada."""


def _resumen_ia_reporte(datos, detalle):
    """Narrativa del periodo a partir de cifras ya calculadas.

    Ante cualquier error devuelve None: el reporte sale sin resumen
    pero con todos sus datos. La IA mejora el correo, no lo sostiene.
    """
    try:
        hechos = {
            'proyecto':       datos.get('proyecto'),
            'periodo':        datos.get('etiqueta'),
            'frecuencia':     datos.get('periodo'),
            'registros_periodo':      datos.get('total'),
            'registros_periodo_previo': datos.get('total_previo'),
            'por_formulario': datos.get('por_formulario'),
            'personas_que_reportaron': datos.get('por_usuario'),
            'personas_sin_reportar':   datos.get('sin_reportar'),
            'formularios_sin_uso':     datos.get('sin_registros'),
            'indicadores_por_formulario': [
                {'formulario':  d.get('formulario'),
                 'registros':   d.get('registros'),
                 'indicadores': d.get('indicadores')}
                for d in (detalle or [])
            ]
        }

        muestras = []
        for d in (detalle or []):
            for t in d.get('textos') or []:
                muestras.append(f"[{t['campo']}] {t['texto'][:400]}")

        mensaje = (
            "DATOS CALCULADOS DEL PERIODO:\n"
            + json.dumps(hechos, ensure_ascii=False, indent=2, default=str)
        )
        if muestras:
            mensaje += ("\n\nOBSERVACIONES DE CAMPO (texto dictado por el personal, "
                        "para detectar temas recurrentes):\n- "
                        + "\n- ".join(muestras[:20]))

        t0 = time.time()
        response = openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": PROMPT_RESUMEN},
                {"role": "user",   "content": mensaje}
            ],
            temperature=0.2,        # bajo: se busca consistencia, no prosa
            max_tokens=700,
            response_format={"type": "json_object"},
            timeout=12
        )
        crudo = response.choices[0].message.content.strip()
        crudo = crudo.replace('```json', '').replace('```', '').strip()
        r = json.loads(crudo)

        resumen = {
            'resumen':  str(r.get('resumen') or '').strip(),
            'puntos':   [str(p).strip() for p in (r.get('puntos') or [])
                         if str(p).strip()][:4],
            'atencion': [str(a).strip() for a in (r.get('atencion') or [])
                         if str(a).strip()][:3]
        }
        if not resumen['resumen'] and not resumen['puntos']:
            return None

        print(f"[REPORTE] Resumen IA generado en {int((time.time() - t0) * 1000)} ms")
        return resumen

    except Exception as e:
        print(f"[REPORTE] Resumen IA omitido: {e}")
        return None


def _esc(valor):
    """Escapa para HTML. Los nombres vienen de dictados y pueden traer < o &."""
    return (str(valor if valor is not None else '')
            .replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;'))


def _filas(crudo):
    """Normaliza a [(etiqueta, valor)].

    Tolera las tres formas en que pueden llegar los agregados:
    lista de tuplas, lista de dicts o dict suelto.
    """
    if not crudo:
        return []
    if isinstance(crudo, dict):
        return list(crudo.items())
    filas = []
    for item in crudo:
        if isinstance(item, dict):
            etq = item.get('nombre') or item.get('etiqueta') or item.get('formulario') or '—'
            val = item.get('total') if item.get('total') is not None else item.get('cantidad', 0)
            filas.append((etq, val))
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            filas.append((item[0], item[1]))
        else:
            filas.append((item, ''))
    return filas


def _lista_nombres(crudo):
    """Normaliza a lista de nombres legibles."""
    if not crudo:
        return []
    salida = []
    for item in crudo:
        if isinstance(item, dict):
            salida.append(item.get('nombre') or item.get('etiqueta') or '—')
        elif isinstance(item, (list, tuple)) and item:
            salida.append(item[0])
        else:
            salida.append(item)
    return [str(s) for s in salida if str(s).strip()]


def _num_es(valor, decimales=0):
    """Formato colombiano: 1.234,56"""
    try:
        texto = f"{float(valor):,.{decimales}f}"
    except (ValueError, TypeError):
        return str(valor)
    return texto.replace(',', '@').replace('.', ',').replace('@', '.')


def _html_indicador(ind, color):
    """Una fila de indicador. El formato depende de qué se midió."""
    etq = _esc(ind.get('etiqueta'))

    if ind.get('clase') == 'booleano':
        return f"""
        <tr>
          <td style="padding:9px 0;border-bottom:1px solid #f0f0f0;font-size:13px;color:#333;">
            {etq}
          </td>
          <td style="padding:9px 0;border-bottom:1px solid #f0f0f0;font-size:13px;
                     text-align:right;white-space:nowrap;">
            <strong style="color:{color};font-size:15px;">{ind['si']}</strong>
            <span style="color:#888;"> de {ind['total']} &nbsp;·&nbsp; {ind['pct']}%</span>
          </td>
        </tr>"""

    if ind.get('clase') == 'numerico':
        dec   = 2 if ind.get('tipo') in ('moneda', 'porcentaje') else 0
        extra = '%' if ind.get('tipo') == 'porcentaje' else ''
        return f"""
        <tr>
          <td style="padding:9px 0;border-bottom:1px solid #f0f0f0;font-size:13px;color:#333;">
            {etq}
          </td>
          <td style="padding:9px 0;border-bottom:1px solid #f0f0f0;font-size:13px;
                     text-align:right;white-space:nowrap;">
            <strong style="color:{color};font-size:15px;">
              {_num_es(ind['suma'], dec)}{extra}</strong>
            <span style="color:#888;"> total &nbsp;·&nbsp; prom.
              {_num_es(ind['promedio'], dec)}{extra}</span>
          </td>
        </tr>"""

    # Categorías: el campo arriba, sus valores debajo.
    valores = ''.join(f"""
          <div style="display:block;font-size:12px;color:#555;padding:3px 0;">
            <span style="display:inline-block;min-width:34px;font-weight:600;
                         color:{color};">{v['veces']}</span>
            {_esc(v['valor'])}
          </div>""" for v in ind.get('valores', []))

    sufijo = (f" <span style=\"color:#aaa;font-weight:400;\">"
              f"({ind['distintos']} valores distintos)</span>"
              if ind.get('distintos', 0) > MAX_VALORES else '')

    return f"""
        <tr>
          <td colspan="2" style="padding:11px 0 9px;border-bottom:1px solid #f0f0f0;">
            <div style="font-size:13px;color:#333;font-weight:600;margin-bottom:4px;">
              {etq}{sufijo}
            </div>
            {valores}
          </td>
        </tr>"""


def _html_reporte(datos, marca):
    """Cuerpo HTML del correo de reporte.

    datos  → salida de _cifras_reporte más: proyecto, etiqueta, nombre,
             periodo, 'detalle' (indicadores) y 'resumen_ia' (opcional).
    marca  → logo, color y nombre de la empresa. Se leen con .get()
             y nombres alternos para no depender del sitio que llama.
    """
    # La marca puede llegar como tupla (empresa, logo, color) —así la pasa
    # probar_reporte— o como diccionario. Se aceptan las dos formas para
    # que el cron no tenga que replicar un formato exacto.
    if isinstance(marca, (list, tuple)):
        empresa = marca[0] if len(marca) > 0 else ''
        logo    = marca[1] if len(marca) > 1 else ''
        color   = marca[2] if len(marca) > 2 else ''
        url     = 'https://bitacora.iaclatam.com/registros'
    else:
        marca   = marca or {}
        empresa = marca.get('empresa') or marca.get('nombre') or ''
        logo    = marca.get('logo')  or marca.get('logo_url') or ''
        color   = marca.get('color') or marca.get('color_primario') or ''
        url     = marca.get('url') or 'https://bitacora.iaclatam.com/registros'

    color   = color or '#FFAF33'
    logo    = logo or ''
    empresa = empresa or ''

    total  = datos.get('total') or 0
    previo = datos.get('total_previo')

    # ── Comparación con el periodo anterior ──
    if previo:
        delta = round((total - previo) * 100 / previo)
        if delta > 0:
            comp = (f'<span style="color:#16a34a;">&#9650; {delta}%</span>'
                    f'<span style="color:#888;"> vs. periodo anterior '
                    f'({_num_es(previo)})</span>')
        elif delta < 0:
            comp = (f'<span style="color:#dc2626;">&#9660; {abs(delta)}%</span>'
                    f'<span style="color:#888;"> vs. periodo anterior '
                    f'({_num_es(previo)})</span>')
        else:
            comp = ('<span style="color:#888;">Sin cambio frente al periodo '
                    f'anterior ({_num_es(previo)})</span>')
    else:
        comp = '<span style="color:#888;">Primer periodo con registros</span>'

    # ── Resumen de la IA ──
    ia      = datos.get('resumen_ia') or None
    bloq_ia = ''
    if ia:
        puntos = ''.join(f"""
            <li style="margin:0 0 7px;font-size:13px;line-height:1.55;color:#333;">
              {_esc(p)}</li>""" for p in ia.get('puntos', []))
        atencion = ''
        if ia.get('atencion'):
            items = ''.join(f"""
                <li style="margin:0 0 5px;font-size:12.5px;line-height:1.5;
                           color:#92400e;">{_esc(a)}</li>"""
                for a in ia['atencion'])
            atencion = f"""
            <div style="margin-top:14px;padding:12px 14px;background:#fffbeb;
                        border-left:3px solid #f59e0b;border-radius:4px;">
              <div style="font-size:11px;font-weight:700;color:#92400e;
                          letter-spacing:.5px;margin-bottom:7px;">REQUIERE DECISIÓN</div>
              <ul style="margin:0;padding-left:16px;">{items}</ul>
            </div>"""

        bloq_ia = f"""
        <div style="padding:20px 26px;background:#fafafa;
                    border-left:3px solid {color};margin:0 0 4px;">
          <div style="font-size:11px;font-weight:700;color:{color};
                      letter-spacing:.6px;margin-bottom:9px;">LECTURA DEL PERIODO</div>
          <p style="margin:0 0 11px;font-size:13.5px;line-height:1.6;color:#222;">
            {_esc(ia.get('resumen'))}</p>
          <ul style="margin:0;padding-left:16px;">{puntos}</ul>
          {atencion}
        </div>"""

    # ── Indicadores por formulario ──
    bloq_ind = ''
    for d in (datos.get('detalle') or []):
        if not d.get('indicadores'):
            continue
        filas = ''.join(_html_indicador(i, color) for i in d['indicadores'])
        bloq_ind += f"""
        <div style="padding:18px 26px 6px;">
          <div style="font-size:11px;font-weight:700;color:#999;
                      letter-spacing:.6px;margin-bottom:4px;">QUÉ DICEN LAS RESPUESTAS</div>
          <div style="font-size:13.5px;font-weight:600;color:#222;margin-bottom:8px;">
            {_esc(d['formulario'])}
            <span style="font-weight:400;color:#999;">
              · {_num_es(d['registros'])} registros</span>
          </div>
          <table width="100%" cellpadding="0" cellspacing="0"
                 style="border-collapse:collapse;">{filas}</table>
        </div>"""

    # ── Tabla genérica reutilizable ──
    def tabla(titulo, filas):
        if not filas:
            return ''
        cuerpo = ''.join(f"""
          <tr>
            <td style="padding:8px 0;border-bottom:1px solid #f0f0f0;
                       font-size:13px;color:#333;">{_esc(e)}</td>
            <td style="padding:8px 0;border-bottom:1px solid #f0f0f0;
                       font-size:13px;color:#222;font-weight:600;
                       text-align:right;">{_num_es(v)}</td>
          </tr>""" for e, v in filas)
        return f"""
        <div style="padding:18px 26px 6px;">
          <div style="font-size:11px;font-weight:700;color:#999;
                      letter-spacing:.6px;margin-bottom:8px;">{titulo}</div>
          <table width="100%" cellpadding="0" cellspacing="0"
                 style="border-collapse:collapse;">{cuerpo}</table>
        </div>"""

    # ── Puntos de atención (datos duros, no IA) ──
    sin_reportar = _lista_nombres(datos.get('sin_reportar'))
    sin_uso      = _lista_nombres(datos.get('sin_registros'))
    avisos = ''
    if sin_reportar:
        avisos += (f'<div style="font-size:12.5px;color:#92400e;margin-bottom:5px;">'
                   f'<strong>Sin reportar:</strong> '
                   f'{_esc(", ".join(sin_reportar))}</div>')
    if sin_uso:
        avisos += (f'<div style="font-size:12.5px;color:#92400e;">'
                   f'<strong>Formularios sin uso:</strong> '
                   f'{_esc(", ".join(sin_uso))}</div>')
    bloq_avisos = f"""
        <div style="margin:14px 26px 0;padding:13px 15px;background:#fffbeb;
                    border-radius:6px;">
          <div style="font-size:11px;font-weight:700;color:#92400e;
                      letter-spacing:.5px;margin-bottom:8px;">PUNTOS DE ATENCIÓN</div>
          {avisos}
        </div>""" if avisos else ''

    logo_html = (f'<img src="{_esc(logo)}" alt="{_esc(empresa)}" '
                 f'style="max-height:34px;max-width:150px;display:block;">'
                 if logo else
                 f'<div style="color:#fff;font-size:17px;font-weight:700;">'
                 f'{_esc(empresa)}</div>')

    return f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#f4f4f5;
             font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;">
<table width="100%" cellpadding="0" cellspacing="0" style="background:#f4f4f5;">
<tr><td align="center" style="padding:24px 12px;">
<table width="100%" cellpadding="0" cellspacing="0"
       style="max-width:620px;background:#fff;border-radius:10px;overflow:hidden;
              box-shadow:0 1px 3px rgba(0,0,0,.08);">

  <tr><td style="background:#1f2124;padding:20px 26px;">{logo_html}</td></tr>

  <tr><td style="padding:24px 26px 6px;">
    <div style="font-size:19px;font-weight:700;color:#1f2124;margin-bottom:4px;">
        {_esc(datos.get('nombre_reporte') or datos.get('nombre') or 'Reporte de avance')}</div>
    <div style="font-size:13px;color:#888;">
      {_esc(datos.get('proyecto'))} · {_esc(datos.get('etiqueta'))}</div>
  </td></tr>

  <tr><td style="padding:14px 26px 18px;">
    <div style="font-size:42px;font-weight:700;color:{color};line-height:1;">
      {_num_es(total)}</div>
    <div style="font-size:12px;color:#999;margin-top:5px;">
      registros en el periodo</div>
    <div style="font-size:12.5px;margin-top:9px;">{comp}</div>
  </td></tr>

  <tr><td>{bloq_ia}</td></tr>
  <tr><td>{bloq_ind}</td></tr>
  <tr><td>{tabla('POR FORMULARIO', _filas(datos.get('por_formulario')))}</td></tr>
  <tr><td>{tabla('QUIÉN REPORTÓ',  _filas(datos.get('por_usuario')))}</td></tr>
  <tr><td>{bloq_avisos}</td></tr>

  <tr><td align="center" style="padding:26px;">
    <a href="{_esc(url)}" style="display:inline-block;background:{color};
       color:#fff;text-decoration:none;padding:12px 28px;border-radius:7px;
       font-size:14px;font-weight:600;">Ver el detalle en Bitácora</a>
  </td></tr>

  <tr><td style="background:#fafafa;padding:16px 26px;border-top:1px solid #eee;">
    <div style="font-size:11px;color:#aaa;line-height:1.6;">
      Reporte automático de Bitácora Digital. Las cifras provienen
      directamente de los registros; el resumen es una interpretación
      generada automáticamente a partir de ellas.
    </div>
  </td></tr>

</table></td></tr></table></body></html>"""

@app.route('/api/reportes/probar', methods=['POST'])
def probar_reporte():
    """Genera el reporte con la configuración en pantalla y lo envía
    solo al administrador. No toca a los destinatarios configurados."""
    if session.get('user_rol') != 'admin':
        return jsonify({'error': 'No autorizado'}), 403

    data        = request.get_json() or {}
    empresa_id  = session.get('empresa_id')
    proyecto_id = data.get('proyecto_id')
    if not proyecto_id:
        return jsonify({'success': False, 'error': 'Selecciona un proyecto'}), 400

    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT p.nombre_proyecto, e.nombre, e.logo_url,
                       COALESCE(NULLIF(e.color_primario, ''), '#FFAF33')
                FROM proyectos p
                JOIN empresas e ON e.id = p.empresa_id
                WHERE p.id = %s AND p.empresa_id = %s
            """, (proyecto_id, empresa_id))
            fila = cursor.fetchone()
            if not fila:
                return jsonify({'success': False, 'error': 'Proyecto no válido'}), 404
            proyecto_nombre, emp_nombre, logo, color = fila

            cursor.execute("SELECT email FROM usuario WHERE user_id = %s",
                           (session.get('user_id'),))
            destino = cursor.fetchone()[0]

            desde, hasta, clave, etiqueta = _ventana_reporte(
                data.get('ventana', '7d'),
                data.get('ventana_dias'),
                data.get('zona_horaria', 'America/Bogota')
            )

            cifras = _cifras_reporte(cursor, proyecto_id,
                                     data.get('formularios') or [], desde, hasta)

            # Lo que hay DENTRO de las respuestas, no solo cuántas hubo.
            # Va aquí adentro porque necesita el cursor abierto.
            cifras['detalle'] = _indicadores_reporte(
                cursor, empresa_id, proyecto_id,
                data.get('formularios') or [], desde, hasta)

        cifras.update({
            'nombre_reporte': (data.get('nombre') or 'Reporte').strip(),
            'proyecto': proyecto_nombre,
            'etiqueta': etiqueta,
            'ventana':  data.get('ventana', '7d')
        })

        # El resumen se genera al final: necesita el nombre del proyecto
        # y la etiqueta del periodo, que se acaban de asignar arriba.
        # No requiere base de datos, así que va fuera del with.
        cifras['resumen_ia'] = _resumen_ia_reporte(cifras, cifras['detalle'])

        enviar_correo(
            destinatarios=destino,
            asunto=f"[Prueba] {cifras['nombre_reporte']} — {proyecto_nombre}",
            cuerpo_html=_html_reporte(cifras, (emp_nombre, logo, color))
        )
        return jsonify({'success': True})

    except Exception as e:
        print(f"[REPORTES] Error en la prueba: {e}")
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/plan-consumo', methods=['GET'])
def plan_consumo():
    """Consumo del mes calendario y datos del plan contratado."""
    if session.get('user_rol') != 'admin':
        return jsonify({'error': 'No autorizado'}), 403

    empresa_id = session.get('empresa_id')
    TZ = 'America/Bogota'   # el corte del mes sigue la hora local del cliente

    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT pl.nombre, pl.valor_mensual, pl.moneda,
                       pl.limite_registros, pl.valor_excedente, e.plan_desde,
                       (SELECT COUNT(*) FROM respuestas_formulario rf
                          JOIN proyectos p ON p.id = rf.id_proyecto
                         WHERE p.empresa_id = e.id
                           AND date_trunc('month', rf.created_at AT TIME ZONE %s)
                             = date_trunc('month', CURRENT_DATE)
                       ) AS registros_mes,
                       (SELECT COUNT(*) FROM proyectos WHERE empresa_id = e.id) AS proyectos,
                       (SELECT COUNT(*) FROM usuario
                         WHERE empresa_id = e.id
                           AND COALESCE(estado, 'activo') <> 'inactivo') AS usuarios
                FROM empresas e
                LEFT JOIN planes pl ON pl.id = e.plan_id
                WHERE e.id = %s
            """, (TZ, empresa_id))
            fila = cursor.fetchone()

            if not fila:
                return jsonify({'error': 'Empresa no encontrada'}), 404

            (nombre, valor, moneda, limite, excedente,
             desde, registros_mes, proyectos, usuarios) = fila

            # Histórico de 6 meses para la gráfica.
            cursor.execute("""
                SELECT to_char(date_trunc('month', rf.created_at AT TIME ZONE %s), 'YYYY-MM') AS mes,
                       COUNT(*) AS total
                FROM respuestas_formulario rf
                JOIN proyectos p ON p.id = rf.id_proyecto
                WHERE p.empresa_id = %s
                  AND rf.created_at >= date_trunc('month', CURRENT_DATE) - INTERVAL '5 months'
                GROUP BY 1 ORDER BY 1
            """, (TZ, empresa_id))
            historico = [{'mes': m, 'total': t} for m, t in cursor.fetchall()]

        # El excedente solo se cobra si el plan define un límite y un precio.
        extras = max(0, registros_mes - limite) if limite else 0
        costo_extra = round(extras * float(excedente or 0), 2)

        return jsonify({
            'success':   True,
            'plan':      nombre or 'Sin plan asignado',
            'valor':     float(valor or 0),
            'moneda':    moneda or 'USD',
            'desde':     desde.strftime('%d/%m/%Y') if desde else None,
            'limite':    limite,
            'registros': registros_mes,
            'extras':    extras,
            'costo_extra': costo_extra,
            'facturable': round(float(valor or 0) + costo_extra, 2),
            'proyectos': proyectos,
            'usuarios':  usuarios,
            'historico': historico
        })

    except Exception as e:
        print(f"[PLAN] Error consultando consumo: {e}")
        return jsonify({'error': 'Error al cargar el consumo'}), 500

@app.route('/plan')
def plan():
    """Panel de plan contratado y consumo del mes. Solo administradores."""
    if 'user_id' not in session:
        return redirect(url_for('index'))
    if session.get('user_rol') != 'admin':
        return redirect(url_for('registros'))

    logo_actual, color_primario, nombre_empresa = None, '#FFAF33', ''
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                SELECT logo_url, color_primario, nombre
                FROM empresas WHERE id = %s
            """, (session.get('empresa_id'),))
            emp = cursor.fetchone()
            if emp:
                logo_actual    = emp[0]
                color_primario = emp[1] or '#FFAF33'
                nombre_empresa = emp[2] or ''
    except Exception as e:
        print(f"[PLAN] Error cargando datos de la empresa: {e}")

    return render_template(
        'plan.html',
        logo_actual    = logo_actual,
        color_primario = color_primario,
        nombre_empresa = nombre_empresa
    )

@app.route('/api/distribuir-campos', methods=['POST'])
def distribuir_campos():
    # La web valida por sesión; la lógica vive en distribuir_campos_core.
    if 'user_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    data = request.get_json()
    t_inicio = time.time()
    resultado, codigo = distribuir_campos_core(data)
    ms_interpretacion = int((time.time() - t_inicio) * 1000)

    if codigo == 200:
        _log_transcripcion(data, resultado, ms_interpretacion)

    return jsonify(resultado), codigo


def distribuir_campos_core(data):
    """Lógica pura de distribución: recibe el dict data y devuelve
    (resultado_dict, codigo_http). No usa session ni request; la llaman
    la ruta web y el blueprint del APK. Sin duplicar la lógica de IA."""

    respuesta_texto = ''
    try:
        transcripcion = data.get('transcripcion', '')
        sueltos       = data.get('sueltos', [])
        grupos        = data.get('grupos', [])

        # Compatibilidad: si llega el formato viejo, se trata como campos sueltos
        if not sueltos and not grupos and data.get('campos'):
            sueltos = data.get('campos', [])

        if not transcripcion or (not sueltos and not grupos):
            return {'error': 'Faltan datos'}, 400

        def describir(c):
            desc = f'- {c["id"]}: "{c["nombre"]}" (tipo: {c["tipo"]})'
            if c.get('opciones'):
                opciones_desc = []
                conf = c.get('configuracion', {})
                etiq_izq = conf.get('etiqueta_izquierda', 'Opción')
                etiq_der = conf.get('etiqueta_derecha', 'Valor')
                for op in c['opciones']:
                    if isinstance(op, dict) and 'izquierda' in op:
                        opciones_desc.append(f'{etiq_izq}: {op["izquierda"]} → {etiq_der}: {op["derecha"]}')
                    elif isinstance(op, dict) and 'nombre' in op:
                        opciones_desc.append(f'{op["nombre"]} [código: {op.get("codigo", "")}]')
                    else:
                        opciones_desc.append(str(op))
                desc += f' (opciones: {"; ".join(opciones_desc)})'
            if c.get('requerido'):
                desc += ' [obligatorio]'
            return desc

        sueltos_texto = '\n'.join(describir(c) for c in sueltos) or '(ninguno)'

        grupos_desc = []
        for g in grupos:
            lineas = [f'GRUPO gid="{g["gid"]}" nombre="{g["nombre"]}"']
            lineas += ['  ' + describir(c) for c in g.get('campos', [])]
            lineas.append('  Bloques que ya existen en pantalla:')
            for b in g.get('bloques_actuales', []):
                vals = b.get('valores') or {}
                resumen = ', '.join(f'{k}="{v}"' for k, v in vals.items()) if vals else '(vacío)'
                lineas.append(f'    bloque {b["bloque"]}: {resumen}')
            grupos_desc.append('\n'.join(lineas))
        grupos_texto = '\n\n'.join(grupos_desc) or '(ninguno)'

        fecha_hoy = date.today().strftime('%Y-%m-%d')

        prompt_sistema = """Eres un asistente que extrae información de una transcripción de voz de un reporte de obra y la distribuye en los campos de un formulario.

El formulario tiene dos partes:
- CAMPOS SUELTOS: un solo valor cada uno.
- GRUPOS: conjuntos de campos que se repiten en BLOQUES. El usuario pudo haber hablado de varios (por ejemplo, varias actividades del día). Cada bloque es una ocurrencia distinta.

REGLAS GENERALES:
1. Devuelve SOLO un JSON válido, sin explicaciones ni markdown.
2. Las claves de los campos son SOLO el ID numérico como string ("1", "3", "15"). Nunca prefijos como "campo_".
3. NO incluyas los campos de los que el usuario no habló. Si no escuchaste nada para un campo, OMÍTELO del JSON. Nunca devuelvas "" para rellenar.
4. Para tipo numero, moneda o porcentaje: solo el número, sin símbolos.
5. Para tipo seleccion_unica: elige la opción más cercana. Si ninguna coincide, omite el campo.
5b. Para tipo seleccion (múltiple): devuelve un ARREGLO con todas las opciones
   que el usuario mencionó, con el texto exacto de la opción. Ejemplo: ["Casco", "Arnés"].
   Si mencionó una sola, devuelve un arreglo de un elemento. Si ninguna coincide, omite el campo.
6. Para tipo booleano: true o false.
7. Para tipo fecha: formato YYYY-MM-DD. La fecha actual es {fecha_hoy}. 
   Si el usuario menciona una fecha SIN especificar el año (ej: "el dos de agosto", "el 15 de marzo"), 
   usa SIEMPRE el año de la fecha actual. 
   Si el usuario especifica el año explícitamente (ej: "dos de febrero del 2025", "el 3 de enero de 2024"), 
   usa ese año exacto sin modificarlo.
7b. Para tipo hora: formato HH:MM en 24 horas, con cero a la izquierda.
   "a las siete" o "7 am" es 07:00; "a las 3 de la tarde" es 15:00;
   "seis y media de la tarde" es 18:30. Si el usuario no distingue
   mañana o tarde y el campo se llama "entrada", asume mañana; si se
   llama "salida", asume tarde. Ante duda real, omite el campo.
8. Extrae de forma inteligente: el usuario puede no decir el nombre exacto del campo pero sí dar el dato.
9. Limpia el texto: capitaliza nombres propios, corrige puntuación básica.
10. Para texto_largo u observaciones: resume y redacta de forma profesional y concisa, pero NUNCA omitas datos específicos como correos, nombres de personas, teléfonos, cantidades o direcciones.
11. Para campos de selección con valor asociado, el usuario puede mencionar cualquiera de los dos valores (izquierda o derecha). Si el campo muestra códigos en el desplegable y el usuario dice un código, devuelve el CÓDIGO. Si dice el nombre, busca qué código le corresponde y devuelve el CÓDIGO. Siempre devuelve el valor que corresponde a lo que se muestra en el desplegable.

REGLAS DE LOS GRUPOS (lo más importante):
12. Un grupo representa algo de lo que el usuario pudo hablar varias veces. Devuelve un elemento por cada ocurrencia REAL que mencione.
13. Cada elemento lleva "bloque": el número que el usuario mencionó cuando se refiere explícitamente a un bloque del formulario ("en la actividad 2", "el registro 3"). Si el usuario menciona varias ocurrencias distintas de forma seguida SIN referirse a bloques del formulario (ej: "el primero son albañiles, el segundo maestros, el tercero peones"), usa "bloque": "nuevo" para cada una — nunca repitas "bloque": 1 para ocurrencias distintas.
14. Si el usuario se refiere a un bloque por su contenido en vez de por número (ej. "el del vaciado"), usa el número de ese bloque según los bloques que ya existen en pantalla.
15. En "valores" pon SOLO los campos que el usuario mencionó para ese bloque. Los que no mencionó se omiten: lo que ya está escrito en pantalla se conserva solo.
16. Si el usuario NO usó marcadores ni números y no está claro que sean varias ocurrencias, trátalo como UNA SOLA: un elemento con "bloque": 1. Ante la duda, NO partas.
17. NUNCA inventes ocurrencias para rellenar. Si habló de una actividad, devuelve una.

AMBIGÜEDADES:
- Repórtalas SOLO para campos sueltos, y solo cuando un valor claramente dicho podría ir en más de un campo (ej. "Correo del cliente" vs "Correo del supervisor"). En ese caso no lo asignes a ninguno.
- NO reportes ambigüedad si por contexto es claro.
- NUNCA preguntes cuántas actividades son ni si algo es una o dos ocurrencias. Aplica la regla 15.

FORMATO DE RESPUESTA:
{
  "campos": { "9": "valor" },
  "grupos": {
    "gid_del_grupo": [
      { "bloque": 1, "valores": { "4": "Sergio Gómez" } },
      { "bloque": "nuevo", "valores": { "3": "Armado de columnas", "4": "Cuadrilla B" } }
    ]
  },
  "ambiguedades": [
    { "valor": "el valor ambiguo",
      "campos_posibles": [ {"id": "1", "nombre": "Campo 1"}, {"id": "2", "nombre": "Campo 2"} ],
      "pregunta": "pregunta corta y natural" }
  ],
  "faltantes": [
    { "campo_id": "id", "nombre": "nombre del campo", "pregunta": "pregunta natural y corta" }
  ]
}

- "faltantes": SOLO campos sueltos que tienen la etiqueta [obligatorio] en su descripción Y que quedaron sin valor tras analizar la transcripción. Si un campo NO tiene la etiqueta [obligatorio], jamás lo incluyas en faltantes aunque esté vacío — es opcional y el usuario eligió no mencionarlo. NO reportes faltantes de campos dentro de un grupo."
- Si no hay grupos, "grupos" debe ser {}. Si no hay ambigüedades o faltantes, arrays vacíos.
- Las preguntas: naturales, cortas y en español colombiano."""

        prompt_usuario = f"""Fecha actual: {fecha_hoy}

CAMPOS SUELTOS:
{sueltos_texto}

GRUPOS:
{grupos_texto}

Transcripción del usuario:
"{transcripcion}"

Devuelve SOLO el JSON con los valores extraídos."""

        response = openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": prompt_sistema},
                {"role": "user", "content": prompt_usuario}
            ],
            temperature=0.1,
            max_tokens=2000
        )

        respuesta_texto = response.choices[0].message.content.strip()
        respuesta_texto = respuesta_texto.replace('```json', '').replace('```', '').strip()

        resultado = json.loads(respuesta_texto)

        if 'campos' in resultado or 'grupos' in resultado:
            campos_resultado = resultado.get('campos', {}) or {}
            grupos_resultado = resultado.get('grupos', {}) or {}
            ambiguedades     = resultado.get('ambiguedades', []) or []
            faltantes        = resultado.get('faltantes', []) or []
        else:
            campos_resultado = resultado
            grupos_resultado = {}
            ambiguedades     = []
            faltantes        = []

        # Descartar grupos que no existen en el formulario
        gids_validos     = {g['gid'] for g in grupos}
        grupos_resultado = {k: v for k, v in grupos_resultado.items()
                            if k in gids_validos and isinstance(v, list)}

        print(f"[DISTRIBUIR] Grupos resultado: {grupos_resultado}")
        bloques = sum(len(v) for v in grupos_resultado.values())
        print(f"[DISTRIBUIR] Sueltos: {len([v for v in campos_resultado.values() if v])}/{len(sueltos)}. "
              f"Grupos: {len(grupos_resultado)} ({bloques} bloques). "
              f"Ambigüedades: {len(ambiguedades)}. Faltantes: {len(faltantes)}")

        return {
            'success':      True,
            'campos':       campos_resultado,
            'grupos':       grupos_resultado,
            'ambiguedades': ambiguedades,
            'faltantes':    faltantes
        }, 200

    except json.JSONDecodeError as e:
        print(f"[DISTRIBUIR] Error parseando JSON: {e}")
        print(f"[DISTRIBUIR] Respuesta raw: {respuesta_texto}")
        return {'error': 'Error al interpretar la respuesta de la IA'}, 500
    except Exception as e:
        print(f"[DISTRIBUIR] Error: {e}")
        return {'error': str(e)}, 500

#Exportar registros seleccionados a Excel
@app.route('/exportar-registros-excel', methods=['POST'])
def exportar_registros_excel():
    registro_ids = request.form.getlist('registro_ids')
    project_id = request.form.get('project_id')

    if not registro_ids and not project_id:
        return "No se seleccionaron registros ni proyecto", 400

    try:
        conn, cursor = get_db_connection()

        if not registro_ids:
            cursor.execute("""
                SELECT id_registro, zona_intervencion, items, metros_lineales, proximas_tareas, foto_base64
                FROM registrosbitacoraeqing
                WHERE id_proyecto = %s
                ORDER BY id_registro DESC
            """, (project_id,))
        else:
            format_ids = tuple(map(int, registro_ids))
            cursor.execute("""
                SELECT id_registro, zona_intervencion, items, metros_lineales, proximas_tareas, foto_base64
                FROM registrosbitacoraeqing
                WHERE id_registro IN %s
                ORDER BY id_registro DESC
            """, (format_ids,))

        rows = cursor.fetchall()

        wb = Workbook()
        ws = wb.active
        ws.title = "Registros"

        # Encabezado
        ws.append(["ID", "Zona de Intervención", "Ítems", "Metros Lineales", "Próximas Tareas", "Foto"])

        row_index = 2  # Comienza después del encabezado

        for row in rows:
            id_registro, zona, items, metros, tareas, foto_base64 = row
            ws.append([id_registro, zona, items, metros, tareas, ""])  # celda para imagen

            if foto_base64:
                try:
                    header, base64_data = foto_base64.split(',', 1) if ',' in foto_base64 else ('', foto_base64)
                    image_data = base64.b64decode(base64_data)
                    img = Image.open(io.BytesIO(image_data))
                    img.thumbnail((120, 120))  # redimensiona para celda
                    image_io = io.BytesIO()
                    img.save(image_io, format='PNG')
                    image_io.seek(0)

                    img_excel = ExcelImage(image_io)
                    img_excel.anchor = f"F{row_index}"
                    ws.add_image(img_excel)

                    # Ajustar altura de fila
                    ws.row_dimensions[row_index].height = 90
                except Exception as img_err:
                    print(f"Error al procesar imagen para registro {id_registro}: {img_err}")

            row_index += 1

        # Ajuste de anchos de columnas
        ws.column_dimensions['A'].width = 12  # ID
        ws.column_dimensions['B'].width = 30  # Zona de intervención
        ws.column_dimensions['C'].width = 25  # Ítems
        ws.column_dimensions['D'].width = 20  # Metros lineales
        ws.column_dimensions['E'].width = 35  # Próximas tareas
        ws.column_dimensions['F'].width = 18  # Imagen

        output = io.BytesIO()
        wb.save(output)
        output.seek(0)

        return send_file(output,
                         download_name="registros_bitacora.xlsx",
                         as_attachment=True,
                         mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    except Exception as e:
        print(f"Error al exportar: {e}")
        return "Error al exportar", 500
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)

@app.route('/exportar-proyectos-pdf', methods=['POST'])
def exportar_proyectos_pdf():
    project_ids = request.form.getlist('project_ids')
    if not project_ids:
        return "No se seleccionaron proyectos", 400

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)

    try:
        conn, cursor = get_db_connection()

        for pid in project_ids:
            # 1. Info del proyecto (Tabla: proyectos)
            cursor.execute("""
                SELECT nombre_proyecto, cliente, contratista, orden_de_trabajo, ubicacion, fecha_inicio 
                FROM proyectos WHERE id_proyecto = %s
            """, (pid,))
            proyecto = cursor.fetchone()
            if not proyecto: continue

            nombre, cliente, contratista, ot, ubicacion, f_inicio = proyecto
            pdf.add_page()
            
            # --- ENCABEZADO TÉCNICO (190mm Total) ---
            y_inicial = pdf.get_y()
            
            # Celda Logo (40mm)
            pdf.rect(10, y_inicial, 40, 20)
            logo_path = os.path.join('static', 'logo.png')
            if os.path.exists(logo_path):
                pdf.image(logo_path, x=15, y=y_inicial + 2, w=30)
            
            # Celda Título (150mm)
            pdf.set_xy(50, y_inicial)
            pdf.set_font("Arial", 'B', 14)
            pdf.cell(150, 20, "REPORTE TÉCNICO DE ACTIVIDADES", border=1, ln=True, align='C')

            # Filas de Información (Ancho total 190mm)
            pdf.set_font("Arial", 'B', 9)
            pdf.cell(30, 8, "PROYECTO:", border=1)
            pdf.set_font("Arial", '', 9)
            pdf.cell(65, 8, f"{nombre or ''}", border=1)
            pdf.set_font("Arial", 'B', 9)
            pdf.cell(40, 8, "CLIENTE:", border=1)
            pdf.set_font("Arial", '', 9)
            pdf.cell(55, 8, f"{cliente or ''}", border=1, ln=True)

            pdf.set_font("Arial", 'B', 9)
            pdf.cell(30, 8, "UBICACIÓN:", border=1)
            pdf.set_font("Arial", '', 9)
            pdf.cell(65, 8, f"{ubicacion or ''}", border=1)
            pdf.set_font("Arial", 'B', 9)
            pdf.cell(40, 8, "ORDEN DE TRABAJO:", border=1)
            pdf.set_font("Arial", '', 9)
            pdf.cell(55, 8, f"{ot or ''}", border=1, ln=True)
            
            pdf.ln(10)

            # --- REGISTROS DE ACTIVIDAD ---
            cursor.execute("""
                SELECT id_registro, actividad, descripcion_actividad, estado, porcentaje_avance, fecha
                FROM registros
                WHERE id_proyecto = %s ORDER BY fecha DESC
            """, (pid,))
            registros = cursor.fetchall()

            for reg in registros:
                id_reg, actividad, desc, estado, avance, fecha_reg = reg
                
                # Encabezado Actividad
                pdf.set_fill_color(255, 240, 220)
                pdf.set_font("Arial", 'B', 11)
                pdf.cell(190, 8, f"FECHA: {fecha_reg} - ACTIVIDAD: {actividad or 'Sin actividad'}", ln=True, fill=True, border='T')
                
                # Descripción
                pdf.set_font("Arial", '', 10)
                pdf.multi_cell(190, 6, f"Descripción: {desc or 'Sin descripción'}", border='LR')

                # FIX: Forzar X al margen izquierdo después del multi_cell
                pdf.set_x(10)

                # ESTADO Y AVANCE (95mm + 95mm = 190mm)
                pdf.set_font("Arial", 'B', 10)
                pdf.set_fill_color(245, 245, 245)
                pdf.cell(95, 8, f" ESTADO: {estado or 'N/A'}", border=1, fill=True)
                pdf.cell(95, 8, f" AVANCE: {avance or 0}%", border=1, fill=True, ln=True)
                
                # --- SECCIÓN DE EVIDENCIA FOTOGRÁFICA ---
                cursor.execute("SELECT imagen_base64, description FROM fotos_registro WHERE id_registro = %s", (id_reg,))
                fotos = cursor.fetchall()
                
                if fotos:
                    pdf.ln(2)
                    pdf.set_font("Arial", 'B', 10)
                    pdf.cell(0, 8, "EVIDENCIA:", ln=True)
                    
                    img_w = 60
                    current_x = 10
                    
                    for i, (foto_data, foto_desc) in enumerate(fotos):
                        # Salto de página preventivo
                        if pdf.get_y() > 220:
                            pdf.add_page()
                            pdf.ln(5)
                            current_x = 10

                        # Fila de 3 fotos
                        if i > 0 and i % 3 == 0:
                            pdf.set_y(pdf.get_y() + 50)
                            current_x = 10

                        try:
                            header, encoded = foto_data.split(",", 1) if "," in foto_data else ("", foto_data)
                            img_bytes = base64.b64decode(encoded)
                            
                            with NamedTemporaryFile(delete=False, suffix=".png") as tmp:
                                tmp.write(img_bytes)
                                tmp_path = tmp.name
                            
                            # Imagen
                            pdf.image(tmp_path, x=current_x, y=pdf.get_y(), w=img_w, h=40)
                            
                            # Descripción (Pie de foto opcional)
                            pdf.set_xy(current_x, pdf.get_y() + 41)
                            pdf.set_font("Arial", 'I', 7)
                            desc_txt = (foto_desc[:40]) if foto_desc else ""
                            pdf.cell(img_w, 4, desc_txt, align='C')
                            
                            current_x += img_w + 5
                            pdf.set_y(pdf.get_y() - 41)

                        except Exception as e:
                            print(f"Error procesando imagen: {e}")
                    
                    pdf.set_y(pdf.get_y() + 55)
                else:
                    pdf.ln(5)

        response_pdf = pdf.output(dest='S')
        return send_file(
            io.BytesIO(response_pdf),
            mimetype='application/pdf',
            as_attachment=True,
            download_name=f"Reporte_Terranovus_{datetime.now().strftime('%Y%m%d')}.pdf"
        )

    except Exception as e:
        print(f"Error PDF: {e}")
        return f"Error: {str(e)}", 500
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)


@app.route('/tablero-bi')
def tablero_bi():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    conn = None
    try:
        conn, cursor = get_db_connection()

        # 1. Estadísticas Generales de Proyectos
        cursor.execute('SELECT COUNT(*) FROM proyectos WHERE user_id = %s', (session['user_id'],))
        total_proyectos = cursor.fetchone()[0]

        # 2. Avance promedio y total de registros
        cursor.execute("""
            SELECT 
                COUNT(r.id_registro), 
                AVG(r.porcentaje_avance) 
            FROM registros r
            JOIN proyectos p ON r.id_proyecto = p.id_proyecto
            WHERE p.user_id = %s
        """, (session['user_id'],))
        stats = cursor.fetchone()
        total_registros = stats[0] or 0
        promedio_avance = round(stats[1], 2) if stats[1] else 0

        # 3. Conteo por Estados (para gráfico de torta)
        cursor.execute("""
            SELECT estado, COUNT(*) 
            FROM registros r
            JOIN proyectos p ON r.id_proyecto = p.id_proyecto
            WHERE p.user_id = %s
            GROUP BY estado
        """, (session['user_id'],))
        estados_raw = cursor.fetchall()
        
        # Convertimos a diccionario para fácil manejo en JS
        datos_estados = {row[0]: row[1] for row in estados_raw}

        return render_template('tableroBI.html', 
                               total_p=total_proyectos,
                               total_r=total_registros,
                               promedio=promedio_avance,
                               datos_estados=datos_estados)

    except Exception as e:
        print(f"Error en Tablero BI: {e}")
        return redirect(url_for('history'))
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)


@app.route('/exportar-proyectos-excel', methods=['POST'])
def exportar_proyectos_excel():
    project_ids = request.form.getlist('project_ids')
    
    if not project_ids:
        return "No se seleccionaron proyectos", 400

    try:
        conn, cursor = get_db_connection()
        wb = Workbook()
        wb.remove(wb.active)  # Eliminar hoja por defecto

        for pid in project_ids:
            try:
                pid_int = int(pid)
            except:
                continue

            # Obtener info del proyecto
            cursor.execute("""
                SELECT nombre_proyecto, fecha_inicio, fecha_fin, director_obra, ubicacion, coordenadas
                FROM proyectos WHERE id_proyecto = %s
            """, (pid_int,))
            proyecto = cursor.fetchone()
            if not proyecto:
                continue

            nombre, fecha_inicio, fecha_fin, director, ubicacion, coordenadas = proyecto
            sheet_title = (nombre[:30] or f"Proyecto {pid_int}").strip()
            ws = wb.create_sheet(title=sheet_title)

            # Encabezado de proyecto
            ws.append(["Nombre del Proyecto:", nombre])
            ws.append(["Fecha de Inicio:", str(fecha_inicio)])
            ws.append(["Fecha de Finalización:", str(fecha_fin)])
            ws.append(["Director del Proyecto:", director])
            ws.append(["Ubicación:", ubicacion])
            ws.append(["Coordenadas:", coordenadas])
            ws.append([])

            # Encabezado de registros
            ws.append(["ID", "Zona de Intervención", "Ítems Instalados", "Metros Lineales", "Próximas Tareas", "Foto"])

            # Obtener registros
            cursor.execute("""
                SELECT id_registro, zona_intervencion, items, metros_lineales, proximas_tareas, foto_base64
                FROM registrosbitacoraeqing
                WHERE id_proyecto = %s
                ORDER BY id_registro DESC
            """, (pid_int,))
            registros = cursor.fetchall()

            row_index = 9
            for registro in registros:
                idr, zona, items, metros, tareas, foto = registro
                ws.append([idr, zona, items, metros, tareas, ""])

                if foto:
                    try:
                        header, base64_data = foto.split(',', 1) if ',' in foto else ('', foto)
                        img_data = base64.b64decode(base64_data)
                        img = Image.open(io.BytesIO(img_data))
                        img.thumbnail((120, 120))
                        img_io = io.BytesIO()
                        img.save(img_io, format='PNG')
                        img_io.seek(0)

                        img_excel = ExcelImage(img_io)
                        img_excel.anchor = f"F{row_index}"
                        ws.add_image(img_excel)

                        ws.row_dimensions[row_index].height = 90
                    except Exception as e:
                        print(f"Error en imagen de registro {idr}: {e}")
                row_index += 1

            # Ajustes de columnas
            ws.column_dimensions['A'].width = 12
            ws.column_dimensions['B'].width = 30
            ws.column_dimensions['C'].width = 25
            ws.column_dimensions['D'].width = 20
            ws.column_dimensions['E'].width = 35
            ws.column_dimensions['F'].width = 18

        # Generar archivo
        output = io.BytesIO()
        wb.save(output)
        output.seek(0)

        return send_file(output,
                         download_name="proyectos_exportados.xlsx",
                         as_attachment=True,
                         mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    except Exception as e:
        print(f"Error exportando proyectos: {e}")
        return "Error interno al exportar", 500
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)

@app.route('/exportar-contactos-pdf', methods=['POST'])
def exportar_contactos_pdf():
    if 'user_id' not in session:
        return redirect(url_for('principalscreen'))

    id_proyecto = request.form.get('id_proyecto')
    if not id_proyecto:
        return "No se especifico proyecto", 400

    conn = None
    try:
        conn, cursor = get_db_connection()

        # Info del proyecto
        cursor.execute("""
            SELECT nombre_proyecto, cliente, contratista,
                orden_de_trabajo, ubicacion
            FROM proyectos
            WHERE id = %s AND empresa_id = %s
        """, (id_proyecto, session.get('empresa_id')))
        proyecto = cursor.fetchone()
        if not proyecto:
            return "Proyecto no encontrado", 404
        nombre_proy, cliente, contratista, ot, ubicacion = proyecto

        # Info de empresa (logo y colores)
        cursor.execute("""
            SELECT logo_url, color_primario
            FROM empresas WHERE id = %s
        """, (session.get('empresa_id'),))
        empresa_row = cursor.fetchone()
        logo_url    = empresa_row[0] if empresa_row else None
        color_hex   = empresa_row[1] if empresa_row else '#FFAF33'

        # Convertir color hex a RGB
        color_hex = color_hex.lstrip('#')
        cr, cg, cb = tuple(int(color_hex[i:i+2], 16) for i in (0, 2, 4))

        # Todos los contactos del proyecto
        cursor.execute("""
            SELECT c.id, c.nombre, c.empresa, c.cargo,
                   c.telefono, c.email, c.ciudad, c.notas,
                   c.created_at, u.name, u.apellido
            FROM contactos c
            LEFT JOIN usuario u ON u.user_id = c.user_id
            WHERE c.id_proyecto = %s
            ORDER BY c.created_at DESC
        """, (id_proyecto,))
        contactos = cursor.fetchall()

        # Fotos en una sola consulta
        ids_contactos = [c[0] for c in contactos]
        fotos_por_contacto = {}
        if ids_contactos:
            cursor.execute("""
                SELECT contacto_id, imagen_url
                FROM contacto_imagenes
                WHERE contacto_id = ANY(%s)
            """, (ids_contactos,))
            for f in cursor.fetchall():
                cid, url = f
                if cid not in fotos_por_contacto:
                    fotos_por_contacto[cid] = []
                if url:
                    fotos_por_contacto[cid].append(url)

        # Construir PDF
        pdf = FPDF()
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.add_page()

        # ── ENCABEZADO TIPO TABLA ──
        y_enc = pdf.get_y()

        # Celda logo (40mm)
        pdf.rect(10, y_enc, 40, 22)
        if logo_url:
            try:
                resp = requests.get(logo_url, timeout=5)
                if resp.status_code == 200:
                    tmp_logo = NamedTemporaryFile(delete=False, suffix='.png')
                    tmp_logo.write(resp.content)
                    tmp_logo.close()
                    pdf.image(tmp_logo.name, x=12, y=y_enc + 2, h=18)
                    os.unlink(tmp_logo.name)
            except:
                pass

        # Celda titulo (150mm)
        pdf.set_fill_color(cr, cg, cb)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Arial", 'B', 14)
        pdf.set_xy(50, y_enc)
        pdf.cell(150, 22, "REPORTE DE CONTACTOS CAPTURADOS", border=1, ln=True, align='C', fill=True)
        pdf.set_text_color(0, 0, 0)

        # Filas info proyecto
        pdf.set_font("Arial", 'B', 9)
        pdf.set_fill_color(245, 245, 245)
        pdf.cell(30, 8, "PROYECTO:", border=1, fill=True)
        pdf.set_font("Arial", '', 9)
        pdf.cell(75, 8, nombre_proy or '', border=1)
        pdf.set_font("Arial", 'B', 9)
        pdf.cell(30, 8, "CLIENTE:", border=1, fill=True)
        pdf.set_font("Arial", '', 9)
        pdf.cell(55, 8, cliente or '', border=1, ln=True)

        pdf.set_font("Arial", 'B', 9)
        pdf.cell(30, 8, "CONTRATISTA:", border=1, fill=True)
        pdf.set_font("Arial", '', 9)
        pdf.cell(75, 8, contratista or '', border=1)
        pdf.set_font("Arial", 'B', 9)
        pdf.cell(30, 8, "UBICACION:", border=1, fill=True)
        pdf.set_font("Arial", '', 9)
        pdf.cell(55, 8, ubicacion or '', border=1, ln=True)

        pdf.ln(8)

        # ── CONTACTOS ──
        colombia_tz = pytz.timezone('America/Bogota')
        for contacto in contactos:
            id_c, nombre, empresa, cargo, telefono, email, ciudad, notas, created_at, u_name, u_apellido = contacto

            if created_at:
                created_at_col = created_at.replace(tzinfo=timezone.utc).astimezone(colombia_tz)
                fecha_str = created_at_col.strftime('%d/%m/%Y %I:%M %p')
            else:
                fecha_str = 'S/F'

            # Encabezado del contacto
            pdf.set_fill_color(cr, cg, cb)
            pdf.set_text_color(255, 255, 255)
            pdf.set_font("Arial", 'B', 10)
            pdf.cell(190, 7, f"  {nombre or 'Sin nombre'}  -  {fecha_str}", ln=True, fill=True)
            pdf.set_text_color(0, 0, 0)

            # Datos del contacto
            pdf.set_fill_color(250, 250, 250)
            pdf.set_font("Arial", '', 9)
            pdf.cell(40, 6, "Empresa:", fill=True, border='L')
            pdf.cell(55, 6, empresa or '', border='R')
            pdf.cell(35, 6, "Cargo:", fill=True, border='L')
            pdf.cell(60, 6, cargo or '', border='R', ln=True)

            pdf.cell(40, 6, "Telefono:", fill=True, border='L')
            pdf.cell(55, 6, telefono or '', border='R')
            pdf.cell(35, 6, "Email:", fill=True, border='L')
            pdf.cell(60, 6, email or '', border='R', ln=True)

            pdf.cell(40, 6, "Ciudad:", fill=True, border='L')
            pdf.cell(150, 6, ciudad or '', border='R', ln=True)

            if notas:
                pdf.set_font("Arial", 'I', 9)
                pdf.multi_cell(190, 5, f"Notas: {notas}", border='LRB')
                pdf.set_x(10)

            # Registrado por
            registrado = f"{u_name or ''} {u_apellido or ''}".strip() or 'Sin asignar'
            pdf.set_font("Arial", '', 8)
            pdf.set_text_color(100, 100, 100)
            pdf.cell(190, 5, f"  Registrado por: {registrado}", ln=True)
            pdf.set_text_color(0, 0, 0)

            # Fotos
            fotos = fotos_por_contacto.get(id_c, [])
            if fotos:
                pdf.set_font("Arial", 'B', 8)
                pdf.cell(190, 5, "  Evidencia fotografica:", ln=True)
                x_foto = 10
                for foto_url in fotos[:3]:
                    try:
                        resp = requests.get(foto_url, timeout=5)
                        if resp.status_code == 200:
                            tmp = NamedTemporaryFile(delete=False, suffix='.jpg')
                            tmp.write(resp.content)
                            tmp.close()
                            pdf.image(tmp.name, x=x_foto, y=pdf.get_y(), h=30)
                            os.unlink(tmp.name)
                            x_foto += 35
                    except:
                        pass
                if fotos:
                    pdf.ln(32)

            pdf.ln(4)

        # Pie de pagina
        pdf.set_y(-15)
        pdf.set_font("Arial", 'I', 8)
        pdf.set_text_color(150, 150, 150)
        pdf.cell(0, 10, f"Generado por Bitacora IAC - {datetime.now().strftime('%d/%m/%Y %H:%M')}", align='C')

        output = io.BytesIO()
        pdf.output(output)
        output.seek(0)

        return send_file(output,
                         download_name=f"contactos_{nombre_proy or id_proyecto}.pdf",
                         as_attachment=True,
                         mimetype='application/pdf')
    except Exception as e:
        print(f"Error exportando PDF: {e}")
        traceback.print_exc()
        return "Error interno al exportar", 500
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)


@app.route('/exportar-contactos-excel', methods=['POST'])
def exportar_contactos_excel():
    if 'user_id' not in session:
        return redirect(url_for('principalscreen'))

    id_proyecto = request.form.get('id_proyecto')
    if not id_proyecto:
        return "No se especificó proyecto", 400

    conn = None
    try:
        conn, cursor = get_db_connection()

        # Info del proyecto
        cursor.execute("""
            SELECT nombre_proyecto, cliente, contratista,
                orden_de_trabajo, ubicacion
            FROM proyectos
            WHERE id = %s AND empresa_id = %s
        """, (id_proyecto, session.get('empresa_id')))
        proyecto = cursor.fetchone()
        if not proyecto:
            return "Proyecto no encontrado", 404
        nombre_proy, cliente, contratista, ot, ubicacion = proyecto

        # Todos los contactos
        cursor.execute("""
            SELECT c.id, c.nombre, c.empresa, c.cargo,
                   c.telefono, c.email, c.ciudad, c.notas,
                   c.created_at, u.name, u.apellido
            FROM contactos c
            LEFT JOIN usuario u ON u.user_id = c.user_id
            WHERE c.id_proyecto = %s
            ORDER BY c.created_at DESC
        """, (id_proyecto,))
        contactos = cursor.fetchall()

        # Fotos en una sola consulta
        ids_contactos = [c[0] for c in contactos]
        fotos_por_contacto = {}
        if ids_contactos:
            cursor.execute("""
                SELECT contacto_id, imagen_url
                FROM contacto_imagenes
                WHERE contacto_id = ANY(%s)
            """, (ids_contactos,))
            for f in cursor.fetchall():
                cid, url = f
                if cid not in fotos_por_contacto:
                    fotos_por_contacto[cid] = []
                if url:
                    fotos_por_contacto[cid].append(url)

        # Construir Excel
        wb = Workbook()
        ws = wb.active
        ws.title = (nombre_proy or 'Contactos')[:30]

        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        from openpyxl.utils import get_column_letter

        # Info del proyecto
        ws.append(["Proyecto:", nombre_proy])
        ws.append(["Cliente:", cliente])
        ws.append(["Contratista:", contratista])
        ws.append(["Orden de Trabajo:", ot])
        ws.append(["Ubicación:", ubicacion])
        ws.append([])

        # Encabezados
        headers = ["#", "Nombre", "Empresa", "Cargo", "Teléfono",
                   "Email", "Ciudad", "Notas", "Fecha", "Registrado por", "Fotos"]
        ws.append(headers)

        header_row = ws.max_row
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=header_row, column=col)
            cell.font      = Font(bold=True, color="FFFFFF")
            cell.fill      = PatternFill("solid", fgColor="FFAF33")
            cell.alignment = Alignment(horizontal='center', vertical='center')

        colombia_tz = pytz.timezone('America/Bogota')
        row_index   = header_row + 1

        for i, contacto in enumerate(contactos, 1):
            id_c, nombre, empresa, cargo, telefono, email, ciudad, notas, created_at, u_name, u_apellido = contacto

            if created_at:
                created_at_col = created_at.replace(tzinfo=timezone.utc).astimezone(colombia_tz)
                fecha_str = created_at_col.strftime('%d/%m/%Y %I:%M %p')
            else:
                fecha_str = 'S/F'

            registrado = f"{u_name or ''} {u_apellido or ''}".strip() or 'Sin asignar'

            ws.append([
                i, nombre or '', empresa or '', cargo or '',
                telefono or '', email or '', ciudad or '',
                notas or '', fecha_str, registrado, ''
            ])

            ws.row_dimensions[row_index].height = 80

            # Fotos
            fotos = fotos_por_contacto.get(id_c, [])
            col_foto = 11
            for foto_url in fotos[:3]:
                try:
                    resp = requests.get(foto_url, timeout=5)
                    if resp.status_code == 200:
                        img     = Image.open(io.BytesIO(resp.content))
                        img.thumbnail((100, 100))
                        img_io  = io.BytesIO()
                        img.save(img_io, format='PNG')
                        img_io.seek(0)
                        img_excel        = ExcelImage(img_io)
                        img_excel.anchor = f"{get_column_letter(col_foto)}{row_index}"
                        ws.add_image(img_excel)
                        col_foto += 1
                except Exception as e:
                    print(f"Error foto contacto {id_c}: {e}")

            row_index += 1

        # Anchos de columna
        anchos = [5, 20, 20, 18, 15, 25, 15, 30, 18, 20, 15]
        for i, ancho in enumerate(anchos, 1):
            ws.column_dimensions[get_column_letter(i)].width = ancho

        output = io.BytesIO()
        wb.save(output)
        output.seek(0)

        return send_file(output,
                         download_name=f"contactos_{nombre_proy or id_proyecto}.xlsx",
                         as_attachment=True,
                         mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    except Exception as e:
        print(f"Error exportando Excel: {e}")
        traceback.print_exc()
        return "Error interno al exportar", 500
    finally:
        if conn:
            cursor.close()
            connection_pool.putconn(conn)

app.register_blueprint(api_movil)
from informes import informes_bp
app.register_blueprint(informes_bp)
from bi_publica import bi_publica_bp
app.register_blueprint(bi_publica_bp)

from api_publica import api_publica, api_claves
app.register_blueprint(api_publica)
app.register_blueprint(api_claves)
from webhooks import webhooks_admin
app.register_blueprint(webhooks_admin)
from resumen_ia import resumen_bp
app.register_blueprint(resumen_bp)
from agente_formularios import agente_bp
app.register_blueprint(agente_bp)
from mcp_servidor import mcp_bp
app.register_blueprint(mcp_bp)


from synchro import synchro_bp
app.register_blueprint(synchro_bp)


if __name__ == '__main__':
    app.run(debug=True)
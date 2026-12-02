"""
lectores_archivo.py — Convierte un archivo subido en algo que el modelo
pueda leer para deducir un formulario.

Dos salidas posibles:

  modo 'texto'   — Excel y Word, donde la estructura ya está en el
                   contenido y rasterizar sólo perdería información.
  modo 'imagen'  — PDF y fotos, donde la estructura de un formato es
                   visual: las cajas, las columnas, las líneas para
                   rellenar. Extraer texto plano de esos da una sopa.

El archivo no se guarda en ninguna parte: se lee, se devuelve lo leído,
y se descarta. El formato de un cliente puede traer datos de ejemplo
reales y no hay razón para conservarlos.
"""

import base64
import io
import os

MAX_BYTES    = 10 * 1024 * 1024    # 10 MB
MAX_PAGINAS  = 5                   # páginas de PDF u hojas de Excel
MAX_FILAS    = 200                 # filas por hoja
MAX_COLUMNAS = 40
MAX_LADO     = 1600                # píxeles del lado mayor de una imagen

EXTENSIONES = {
    '.xlsx': 'excel',  '.xlsm': 'excel',
    '.docx': 'word',
    '.pdf':  'pdf',
    '.png':  'imagen', '.jpg': 'imagen',
    '.jpeg': 'imagen', '.webp': 'imagen',
}


class ArchivoNoSoportado(Exception):
    """El archivo no se puede leer. El mensaje va directo al usuario."""


def _extension(nombre):
    return os.path.splitext(nombre or '')[1].lower()


def _a_data_url(datos, tipo='image/jpeg'):
    return f'data:{tipo};base64,' + base64.b64encode(datos).decode('ascii')


def _reducir(imagen):
    """Baja la imagen a un tamaño razonable y la pasa a JPEG.

    Una foto de celular son varios megapíxeles; mandarla entera al modelo
    cuesta muchos tokens y no mejora la lectura de un formato impreso.
    """
    from PIL import Image

    if imagen.mode not in ('RGB', 'L'):
        imagen = imagen.convert('RGB')
    imagen.thumbnail((MAX_LADO, MAX_LADO), Image.LANCZOS)

    buffer = io.BytesIO()
    imagen.save(buffer, format='JPEG', quality=85, optimize=True)
    return buffer.getvalue()


# ──────────────────────────── Excel ────────────────────────────

def _leer_excel(datos):
    import openpyxl

    # data_only para quedarse con el valor calculado y no con la fórmula:
    # al usuario le interesa qué dice la celda, no cómo se computa.
    libro = openpyxl.load_workbook(io.BytesIO(datos), data_only=True,
                                   read_only=True)
    partes, avisos = [], []

    hojas = libro.sheetnames
    if len(hojas) > MAX_PAGINAS:
        avisos.append(f'El archivo tiene {len(hojas)} hojas; se leyeron '
                      f'las primeras {MAX_PAGINAS}.')
        hojas = hojas[:MAX_PAGINAS]

    for nombre_hoja in hojas:
        hoja = libro[nombre_hoja]
        filas = []
        for i, fila in enumerate(hoja.iter_rows(values_only=True)):
            if i >= MAX_FILAS:
                avisos.append(f'La hoja «{nombre_hoja}» tiene más de '
                              f'{MAX_FILAS} filas; se leyeron las primeras.')
                break
            celdas = ['' if c is None else str(c).strip()
                      for c in fila[:MAX_COLUMNAS]]
            if any(celdas):
                filas.append(' | '.join(celdas).rstrip(' |'))

        if filas:
            partes.append(f'--- Hoja: {nombre_hoja} ---\n' + '\n'.join(filas))

    libro.close()

    if not partes:
        raise ArchivoNoSoportado('El Excel está vacío o no tiene texto legible.')

    return {'modo': 'texto', 'texto': '\n\n'.join(partes),
            'imagenes': [], 'avisos': avisos}


# ──────────────────────────── Word ────────────────────────────

def _leer_word(datos):
    try:
        import docx
    except ImportError:
        raise ArchivoNoSoportado(
            'La lectura de archivos Word no está habilitada en el servidor.')

    documento = docx.Document(io.BytesIO(datos))
    lineas = []

    for parrafo in documento.paragraphs:
        texto = (parrafo.text or '').strip()
        if texto:
            lineas.append(texto)

    for i, tabla in enumerate(documento.tables, start=1):
        lineas.append(f'--- Tabla {i} ---')
        for fila in tabla.rows[:MAX_FILAS]:
            celdas = [(c.text or '').strip() for c in fila.cells]
            if any(celdas):
                lineas.append(' | '.join(celdas))

    if not lineas:
        raise ArchivoNoSoportado('El documento no tiene texto legible.')

    return {'modo': 'texto', 'texto': '\n'.join(lineas[:800]),
            'imagenes': [], 'avisos': []}


# ──────────────────────────── PDF ────────────────────────────

def _leer_pdf(datos):
    try:
        import fitz   # PyMuPDF
    except ImportError:
        raise ArchivoNoSoportado(
            'La lectura de archivos PDF no está habilitada en el servidor.')

    from PIL import Image

    documento = fitz.open(stream=datos, filetype='pdf')
    avisos = []

    total = documento.page_count
    if total > MAX_PAGINAS:
        avisos.append(f'El PDF tiene {total} páginas; se leyeron las '
                      f'primeras {MAX_PAGINAS}.')

    imagenes = []
    # 150 dpi: suficiente para leer etiquetas impresas sin disparar el
    # tamaño. La escala 2 sobre los 72 dpi base da unos 144.
    matriz = fitz.Matrix(2, 2)

    for numero in range(min(total, MAX_PAGINAS)):
        pagina = documento.load_page(numero)
        pix = pagina.get_pixmap(matrix=matriz)
        imagen = Image.open(io.BytesIO(pix.tobytes('png')))
        imagenes.append(_a_data_url(_reducir(imagen)))

    documento.close()

    if not imagenes:
        raise ArchivoNoSoportado('El PDF no tiene páginas legibles.')

    return {'modo': 'imagen', 'texto': '', 'imagenes': imagenes,
            'avisos': avisos}


# ──────────────────────────── Imagen ────────────────────────────

def _leer_imagen(datos):
    from PIL import Image

    try:
        imagen = Image.open(io.BytesIO(datos))
        imagen.load()
    except Exception:
        raise ArchivoNoSoportado('No se pudo abrir la imagen.')

    return {'modo': 'imagen', 'texto': '',
            'imagenes': [_a_data_url(_reducir(imagen))], 'avisos': []}


# ──────────────────────────── Entrada ────────────────────────────

def leer(nombre, datos):
    """Lee un archivo subido.

    Devuelve {'modo', 'texto', 'imagenes', 'avisos', 'nombre'}.
    Levanta ArchivoNoSoportado con un mensaje para mostrarle al usuario.
    """
    if not datos:
        raise ArchivoNoSoportado('El archivo llegó vacío.')
    if len(datos) > MAX_BYTES:
        raise ArchivoNoSoportado(
            f'El archivo pesa más de {MAX_BYTES // (1024 * 1024)} MB.')

    extension = _extension(nombre)
    clase = EXTENSIONES.get(extension)
    if not clase:
        raise ArchivoNoSoportado(
            'Formato no admitido. Se aceptan Excel, Word, PDF e imágenes.')

    lectores = {'excel': _leer_excel, 'word': _leer_word,
                'pdf': _leer_pdf, 'imagen': _leer_imagen}

    try:
        resultado = lectores[clase](datos)
    except ArchivoNoSoportado:
        raise
    except Exception as e:
        # Un archivo corrupto o con una estructura rara no debe caerse con
        # una traza: el usuario tiene que poder entender qué pasó.
        print(f'[LECTOR] Falló la lectura de {nombre}: '
              f'{type(e).__name__}: {e}')
        raise ArchivoNoSoportado(
            'No se pudo leer el archivo. Puede estar dañado o protegido.')

    resultado['nombre'] = nombre
    return resultado

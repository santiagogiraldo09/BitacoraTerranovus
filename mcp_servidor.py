"""
mcp_servidor.py — Servidor MCP de Bitácora.

Expone Bitácora a clientes de IA (Claude, Cursor, Copilot) por el
Model Context Protocol. Es la misma puerta que la API pública, pero
para un consumidor distinto: al otro lado hay un modelo que lee las
descripciones de las herramientas, no un programador que lee docs.

Eso cambia el diseño en tres cosas:

  Pocas herramientas    Tres que se sostienen entre sí, no una por
                        endpoint. La primera da los nombres, la
                        segunda dice qué se puede preguntar, la
                        tercera responde.

  Nombres, no ids       El modelo tiene «Paros de Línea de Empaque»,
                        no el 25. Todo se resuelve por nombre, y el
                        id es sólo una alternativa.

  Nada crudo            Un modelo no puede paginar dos mil filas y
                        sumarlas. Se devuelven agregados calculados
                        por el servidor; si hay más, se dice.

ALCANCE v1: SOLO LECTURA. Sin crear registros, sin adjuntos y sin
datos de contacto. Es deliberado: el día que alguien pregunte qué
sale de Bitácora hacia un proveedor de IA, la respuesta tiene que
caber en una frase.
"""

import json

from flask import Blueprint, Response, g, jsonify, request

mcp_bp = Blueprint('mcp_bp', __name__)

# ══════════════════════════════════════════════════════════════════════
#  Protocolo
# ══════════════════════════════════════════════════════════════════════

# De la más nueva a la más vieja. La 2026-07-28 quitó las sesiones y el
# initialize, pero la mayoría de clientes todavía negocia con las dos
# anteriores: hay que atender ambos caminos o la mitad no conecta.
VERSIONES = ['2026-07-28', '2025-11-25', '2025-06-18']
VERSION_POR_DEFECTO = '2025-06-18'

SERVIDOR = {
    'name':    'bitacora',
    'title':   'Bitácora IAC',
    'version': '0.1.0',
}

INSTRUCCIONES_SERVIDOR = (
    'Bitácora registra lo que pasa en obras y plantas de producción. '
    'Cada empresa tiene proyectos, y en cada proyecto se llenan '
    'formularios desde el celular en campo.\n\n'
    'Empieza siempre por `buscar_proyectos` para saber qué hay. Antes '
    'de pedir un resumen usa `ver_formulario`: te dice por qué campos '
    'se puede agrupar y cuáles son numéricos. Los nombres de proyecto '
    'y formulario funcionan; no hace falta conocer los ids.\n\n'
    'Este servidor sólo consulta. No crea ni modifica nada.'
)

# Tope de filas en cualquier respuesta. Por encima de esto el modelo
# deja de razonar y empieza a resumir mal.
MAX_FILAS = 40

# JSON-RPC
PARSE_ERROR      = -32700
INVALID_REQUEST  = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS   = -32602
INTERNAL_ERROR   = -32603
VERSION_INVALIDA = -32022   # desajuste de versión de protocolo


# ══════════════════════════════════════════════════════════════════════
#  Catálogo de herramientas
#
#  La descripción es la documentación: es lo único que el modelo lee
#  antes de decidir. Vale más tiempo que el código de la herramienta.
# ══════════════════════════════════════════════════════════════════════

HERRAMIENTAS = [
    {
        'name':  'buscar_proyectos',
        'title': 'Buscar proyectos',
        'description': (
            'Lista las obras y proyectos de la empresa, con sus fechas y '
            'qué formularios se llenan en cada uno. Úsala primero: da los '
            'nombres que necesitan las demás herramientas.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'texto': {
                    'type': 'string',
                    'description': ('Filtra por nombre. Omítelo para ver '
                                    'todos.'),
                },
            },
        },
    },
    {
        'name':  'ver_formulario',
        'title': 'Ver la estructura de un formulario',
        'description': (
            'Muestra qué campos tiene un formulario y de qué tipo es cada '
            'uno, indicando cuáles sirven para agrupar y cuáles se pueden '
            'sumar o promediar. Úsala antes de `resumen_registros`: sin '
            'esto estarías adivinando por qué campo agrupar.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'formulario': {
                    'type': 'string',
                    'description': 'Nombre del formulario, o su id.',
                },
            },
            'required': ['formulario'],
        },
    },
    {
        'name':  'resumen_registros',
        'title': 'Resumen agregado de registros',
        'description': (
            'Responde preguntas del tipo «cuántos», «cuál es el que más» o '
            '«cuánto suma» sobre lo registrado en campo. Agrupa por un '
            'campo y devuelve los totales ya calculados, ordenados de mayor '
            'a menor.\n\n'
            'Con operacion=conteo cuenta registros y no necesita medida: es '
            'lo correcto para «cuántos paros hubo por causa». Con suma o '
            'promedio hay que indicar una medida numérica.\n\n'
            'No devuelve registros individuales. Si necesitas el detalle de '
            'uno, dilo: este servidor no lo expone.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'formulario': {
                    'type': 'string',
                    'description': 'Nombre del formulario, o su id.',
                },
                'agrupar_por': {
                    'type': 'string',
                    'description': ('Campo por el que se agrupa, por nombre. '
                                    'Suele ser uno de selección.'),
                },
                'operacion': {
                    'type': 'string',
                    'enum': ['conteo', 'suma', 'promedio'],
                    'description': 'Por defecto conteo.',
                },
                'medida': {
                    'type': 'string',
                    'description': ('Campo numérico a sumar o promediar. '
                                    'Sólo con suma o promedio.'),
                },
                'proyecto': {
                    'type': 'string',
                    'description': ('Limita a un proyecto, por nombre. '
                                    'Omítelo para toda la empresa.'),
                },
                'desde': {'type': 'string',
                          'description': 'Fecha inicial, AAAA-MM-DD.'},
                'hasta': {'type': 'string',
                          'description': 'Fecha final, AAAA-MM-DD.'},
            },
            'required': ['formulario', 'agrupar_por'],
        },
    },
]

POR_NOMBRE = {h['name']: h for h in HERRAMIENTAS}

# Qué alcance de la clave exige cada herramienta.
ALCANCES = {
    'buscar_proyectos':  'proyectos:leer',
    'ver_formulario':    'formularios:leer',
    'resumen_registros': 'registros:leer',
}


# ══════════════════════════════════════════════════════════════════════
#  Respuestas JSON-RPC
# ══════════════════════════════════════════════════════════════════════

def _ok(id_, resultado):
    return jsonify({'jsonrpc': '2.0', 'id': id_, 'result': resultado})


def _error(id_, codigo, mensaje, datos=None):
    cuerpo = {'code': codigo, 'message': mensaje}
    if datos is not None:
        cuerpo['data'] = datos
    return jsonify({'jsonrpc': '2.0', 'id': id_, 'error': cuerpo})


def _texto(contenido, es_error=False):
    """Resultado de una herramienta.

    Un fallo de validación va como error DE LA HERRAMIENTA, no del
    protocolo: así el modelo lo lee y se corrige solo en la siguiente
    llamada, en vez de que el cliente corte la conversación. Es la
    misma lección del asistente de formularios.
    """
    return {
        'content': [{'type': 'text', 'text': contenido}],
        'isError': bool(es_error),
    }


# ══════════════════════════════════════════════════════════════════════
#  Autenticación
# ══════════════════════════════════════════════════════════════════════

def _leer_token():
    cabecera = request.headers.get('Authorization', '')
    if cabecera.lower().startswith('bearer '):
        return cabecera[7:].strip()
    return (request.headers.get('X-API-Key') or '').strip()


def _reto_401():
    """401 con el reto que arranca el inicio de sesión.

    Hoy sólo sirve para que el cliente muestre un error claro. Cuando
    se agregue OAuth, este mismo 401 es el que dispara todo el flujo:
    el descubrimiento empieza aquí y en ningún otro lado.
    """
    recurso = request.url_root.rstrip('/') + '/mcp'
    respuesta = Response(
        json.dumps({'jsonrpc': '2.0', 'id': None,
                    'error': {'code': INVALID_REQUEST,
                              'message': 'Falta la clave de API de Bitácora.'}}),
        status=401, mimetype='application/json')
    respuesta.headers['WWW-Authenticate'] = (
        'Bearer realm="Bitácora", '
        'resource_metadata="' + recurso.replace('/mcp', '') +
        '/.well-known/oauth-protected-resource"')
    return respuesta


# ══════════════════════════════════════════════════════════════════════
#  Resolución por nombre
#
#  El modelo trae nombres. Pedirle ids sería pedirle que recuerde algo
#  que nunca vio.
# ══════════════════════════════════════════════════════════════════════

def _clave(texto):
    from agente_formularios import _clave_nombre
    return _clave_nombre(texto)


def _resolver_proyecto(cursor, referencia):
    """(id, nombre) del proyecto, por id o por nombre. None si no hay."""
    if not referencia:
        return None

    ref = str(referencia).strip()
    permitidos = getattr(g, 'proyectos_permitidos', None)

    sql = """
        SELECT id, nombre_proyecto FROM proyectos
        WHERE empresa_id = %s
    """
    args = [g.empresa_id]
    if permitidos:
        sql += ' AND id = ANY(%s)'
        args.append(list(permitidos))

    cursor.execute(sql, tuple(args))
    filas = cursor.fetchall()

    if ref.isdigit():
        for f in filas:
            if str(f[0]) == ref:
                return f[0], f[1]

    objetivo = _clave(ref)
    for f in filas:
        if _clave(f[1]) == objetivo:
            return f[0], f[1]
    # Coincidencia parcial: «empaque» debería encontrar «Línea de Empaque».
    for f in filas:
        if objetivo and objetivo in _clave(f[1]):
            return f[0], f[1]
    return None


def _resolver_formulario(cursor, referencia):
    """(id, nombre) del formulario, por id o por nombre."""
    if not referencia:
        return None

    ref = str(referencia).strip()
    cursor.execute("""
        SELECT id, nombre FROM formularios WHERE empresa_id = %s
    """, (g.empresa_id,))
    filas = cursor.fetchall()

    if ref.isdigit():
        for f in filas:
            if str(f[0]) == ref:
                return f[0], f[1]

    objetivo = _clave(ref)
    for f in filas:
        if _clave(f[1]) == objetivo:
            return f[0], f[1]
    for f in filas:
        if objetivo and objetivo in _clave(f[1]):
            return f[0], f[1]
    return None


def _resolver_campo(planos, referencia):
    """Campo del formulario, por nombre o por id."""
    if not referencia:
        return None
    ref = str(referencia).strip()

    for c in planos:
        if c['campo_id'] == ref:
            return c
    objetivo = _clave(ref)
    for c in planos:
        if _clave(c['nombre']) == objetivo:
            return c
    for c in planos:
        if objetivo and objetivo in _clave(c['nombre']):
            return c
    return None


def _campos_planos(cursor, formulario_id):
    """Campos del formulario, sueltos y de grupos, en una sola lista."""
    from app import campos_para_bi

    datos  = campos_para_bi(cursor, g.empresa_id, formulario_id) or {}
    planos = []

    for c in datos.get('sueltos', []):
        planos.append({'campo_id': str(c.get('campo_id') or c.get('id')),
                       'nombre':   c.get('nombre') or '',
                       'tipo':     c.get('tipo') or '',
                       'es_grupo': False, 'gid': ''})

    for grupo in datos.get('grupos', []):
        for c in grupo.get('campos', []):
            planos.append({
                'campo_id': str(c.get('campo_id') or c.get('id')),
                'nombre':   f'{grupo.get("nombre", "")} → {c.get("nombre", "")}',
                'tipo':     c.get('tipo') or '',
                'es_grupo': True, 'gid': grupo.get('gid') or ''})

    return planos


# ══════════════════════════════════════════════════════════════════════
#  Herramientas
# ══════════════════════════════════════════════════════════════════════

TIPOS_NUMERICOS = {'numero', 'moneda', 'porcentaje'}
TIPOS_FECHA     = {'fecha'}


def h_buscar_proyectos(cursor, args):
    texto      = (args.get('texto') or '').strip()
    permitidos = getattr(g, 'proyectos_permitidos', None)

    sql = """
        SELECT p.id, p.nombre_proyecto, p.fecha_inicio, p.fecha_fin,
               coalesce(string_agg(f.nombre, ', ' ORDER BY f.nombre), '')
        FROM proyectos p
        LEFT JOIN proyecto_formularios pf ON pf.proyecto_id = p.id
        LEFT JOIN formularios f           ON f.id = pf.formulario_id
        WHERE p.empresa_id = %s
    """
    params = [g.empresa_id]

    if permitidos:
        sql += ' AND p.id = ANY(%s)'
        params.append(list(permitidos))
    if texto:
        sql += ' AND p.nombre_proyecto ILIKE %s'
        params.append(f'%{texto}%')

    sql += """
        GROUP BY p.id, p.nombre_proyecto, p.fecha_inicio, p.fecha_fin
        ORDER BY p.fecha_inicio DESC NULLS LAST, p.nombre_proyecto
        LIMIT %s
    """
    params.append(MAX_FILAS)

    cursor.execute(sql, tuple(params))
    filas = cursor.fetchall()

    if not filas:
        return _texto('No hay proyectos' +
                      (f' que coincidan con «{texto}».' if texto
                       else ' en esta empresa.'))

    lineas = []
    for f in filas:
        periodo = ''
        if f[2] or f[3]:
            periodo = f' · {f[2] or "sin inicio"} a {f[3] or "sin fin"}'
        forms = f'\n   Formularios: {f[4]}' if f[4] else \
                '\n   Sin formularios asignados'
        lineas.append(f'- {f[1]}{periodo}{forms}')

    cabecera = f'{len(filas)} proyecto(s):'
    if len(filas) == MAX_FILAS:
        cabecera += ' (hay más; afina la búsqueda con «texto»)'

    return _texto(cabecera + '\n' + '\n'.join(lineas))


def h_ver_formulario(cursor, args):
    encontrado = _resolver_formulario(cursor, args.get('formulario'))
    if not encontrado:
        return _texto(
            f'No existe un formulario llamado «{args.get("formulario")}» en '
            f'esta empresa. Usa `buscar_proyectos` para ver cuáles hay.',
            es_error=True)

    form_id, form_nombre = encontrado
    planos = _campos_planos(cursor, form_id)

    if not planos:
        return _texto(f'«{form_nombre}» no tiene campos definidos.')

    lineas = []
    for c in planos:
        usos = ['agrupar']
        if c['tipo'] in TIPOS_NUMERICOS:
            usos.append('sumar o promediar')
        if c['tipo'] in TIPOS_FECHA:
            usos.append('filtrar por fecha')
        lineas.append(f'- {c["nombre"]} ({c["tipo"]}) — sirve para: '
                      + ', '.join(usos))

    hay_numericos = any(c['tipo'] in TIPOS_NUMERICOS for c in planos)
    nota = ('\n\nNo hay campos numéricos: en este formulario sólo tiene '
            'sentido operacion=conteo.') if not hay_numericos else ''

    return _texto(f'Formulario «{form_nombre}», {len(planos)} campos:\n'
                  + '\n'.join(lineas) + nota)


def h_resumen_registros(cursor, args):
    from app import calcular_datos_viz

    encontrado = _resolver_formulario(cursor, args.get('formulario'))
    if not encontrado:
        return _texto(
            f'No existe un formulario llamado «{args.get("formulario")}». '
            f'Usa `buscar_proyectos` para ver los que hay.', es_error=True)

    form_id, form_nombre = encontrado
    planos = _campos_planos(cursor, form_id)

    agrupa = _resolver_campo(planos, args.get('agrupar_por'))
    if not agrupa:
        disponibles = ', '.join(c['nombre'] for c in planos[:12])
        return _texto(
            f'«{args.get("agrupar_por")}» no es un campo de «{form_nombre}». '
            f'Campos disponibles: {disponibles}.', es_error=True)

    operacion = (args.get('operacion') or 'conteo').strip()
    if operacion not in ('conteo', 'suma', 'promedio'):
        return _texto(f'La operación «{operacion}» no existe. Usa conteo, '
                      f'suma o promedio.', es_error=True)

    # Con conteo la medida da igual: se cuentan registros. Se manda el
    # mismo campo de agrupación porque el agregador exige uno.
    if operacion == 'conteo':
        medida = agrupa
    else:
        medida = _resolver_campo(planos, args.get('medida'))
        if not medida:
            numericos = [c['nombre'] for c in planos
                         if c['tipo'] in TIPOS_NUMERICOS]
            return _texto(
                f'Para {operacion} hace falta un campo numérico en «medida». '
                + (f'En «{form_nombre}» los numéricos son: '
                   + ', '.join(numericos) + '.' if numericos
                   else f'«{form_nombre}» no tiene campos numéricos, así que '
                        f'sólo admite operacion=conteo.'), es_error=True)
        if medida['tipo'] not in TIPOS_NUMERICOS:
            return _texto(
                f'«{medida["nombre"]}» es de tipo {medida["tipo"]} y no se '
                f'puede {operacion}. Usa operacion=conteo o elige un campo '
                f'numérico.', es_error=True)

    # ── Filtros ──
    filtros = {}
    proyecto_nombre = ''
    if args.get('proyecto'):
        proy = _resolver_proyecto(cursor, args['proyecto'])
        if not proy:
            return _texto(f'No encuentro el proyecto «{args["proyecto"]}».',
                          es_error=True)
        filtros['proyecto_id'] = proy[0]
        proyecto_nombre = proy[1]
    if args.get('desde'):
        filtros['desde'] = args['desde']
    if args.get('hasta'):
        filtros['hasta'] = args['hasta']

    # El dataset tiene la misma forma que arma el tablero. Se reusa el
    # agregador en vez de escribir otro: dos cálculos del mismo número
    # terminan, tarde o temprano, dando resultados distintos.
    dataset = {
        'formulario_id':           form_id,
        'campo_valor':             medida['campo_id'],
        'campo_valor_nombre':      medida['nombre'],
        'campo_agrupacion':        agrupa['campo_id'],
        'campo_agrupacion_nombre': agrupa['nombre'],
        'parte_agrupacion':        'valor',
        'agregacion':              operacion,
        'es_grupo':                medida['es_grupo'],
        'gid':                     medida['gid'],
        'es_tabla':                False,
        'es_temporal':             False,
        'es_agrupado':             False,
        'columnas':                [],
    }

    datos = calcular_datos_viz([dataset], filtros, g.empresa_id,
                               cursor_ext=cursor)
    if 'error' in datos:
        return _texto('No se pudo calcular: ' + str(datos['error']),
                      es_error=True)

    etiquetas = datos.get('labels') or []
    valores   = datos.get('valores') or []

    if not etiquetas:
        return _texto(f'No hay registros de «{form_nombre}» con esos '
                      f'filtros.')

    pares = list(zip(etiquetas, valores))[:MAX_FILAS]
    total = sum(v for v in valores if isinstance(v, (int, float)))

    titulo = {'conteo':   f'Registros de «{form_nombre}»',
              'suma':     f'Suma de {medida["nombre"]}',
              'promedio': f'Promedio de {medida["nombre"]}'}[operacion]

    contexto = f' por {agrupa["nombre"]}'
    if proyecto_nombre:
        contexto += f', en «{proyecto_nombre}»'
    if filtros.get('desde') or filtros.get('hasta'):
        contexto += (f', entre {filtros.get("desde", "el inicio")} y '
                     f'{filtros.get("hasta", "hoy")}')

    lineas = []
    for etiqueta, valor in pares:
        porcentaje = ''
        if operacion != 'promedio' and total:
            porcentaje = f'  ({valor / total * 100:.0f}%)'
        lineas.append(f'- {etiqueta}: {valor:,.0f}'.replace(',', '.')
                      + porcentaje)

    pie = ''
    if operacion != 'promedio':
        pie = f'\nTotal: {total:,.0f}'.replace(',', '.')
    if len(etiquetas) > MAX_FILAS:
        pie += f'\n(se muestran las {MAX_FILAS} primeras de ' \
               f'{len(etiquetas)} categorías)'

    return _texto(f'{titulo}{contexto}:\n' + '\n'.join(lineas) + pie)


EJECUTORES = {
    'buscar_proyectos':  h_buscar_proyectos,
    'ver_formulario':    h_ver_formulario,
    'resumen_registros': h_resumen_registros,
}


# ══════════════════════════════════════════════════════════════════════
#  Endpoint
# ══════════════════════════════════════════════════════════════════════

def _version_negociada(payload):
    """Versión acordada, según lo que pida el cliente.

    Llega de dos formas según la revisión: en los parámetros del
    initialize (hasta 2025-11-25) o en _meta de cada petición
    (2026-07-28, que quitó el handshake).
    """
    pedida = (request.headers.get('MCP-Protocol-Version') or '').strip()
    if not pedida:
        pedida = ((payload.get('params') or {}).get('protocolVersion') or '')
    if not pedida:
        meta = (payload.get('params') or {}).get('_meta') or {}
        pedida = meta.get('io.modelcontextprotocol/protocolVersion') or ''

    if pedida in VERSIONES:
        return pedida
    return VERSION_POR_DEFECTO if not pedida else None


@mcp_bp.route('/mcp', methods=['POST'])
def mcp():
    from api_publica import autenticar_clave
    from app import db_connection

    try:
        payload = request.get_json(force=True, silent=False) or {}
    except Exception:
        return _error(None, PARSE_ERROR, 'JSON inválido.'), 400

    if isinstance(payload, list):
        # El procesamiento por lotes se quitó del protocolo en 2025-06-18.
        return _error(None, INVALID_REQUEST,
                      'Este servidor no acepta lotes.'), 400

    id_      = payload.get('id')
    metodo   = payload.get('method') or ''
    params   = payload.get('params') or {}
    es_aviso = 'id' not in payload

    # ── Descubrimiento: no requiere clave ──
    # Tiene que responder sin autenticación para que el cliente pueda
    # saber con qué está hablando antes de pedirle credenciales a nadie.
    if metodo in ('initialize', 'server/discover'):
        version = _version_negociada(payload)
        if version is None:
            return _error(id_, VERSION_INVALIDA,
                          'Versión de protocolo no soportada.',
                          {'supported': VERSIONES}), 400

        return _ok(id_, {
            'protocolVersion':  version,
            'protocolVersions': VERSIONES,
            'capabilities':     {'tools': {'listChanged': False}},
            'serverInfo':       SERVIDOR,
            'instructions':     INSTRUCCIONES_SERVIDOR,
        })

    if metodo in ('notifications/initialized', 'notifications/cancelled'):
        return Response(status=202)

    if metodo == 'ping':
        return _ok(id_, {})

    # ── De aquí en adelante hace falta la clave ──
    token = _leer_token()
    if not token:
        return _reto_401()

    try:
        with db_connection() as (conn, cursor):
            clave = autenticar_clave(cursor, token)
            if not clave:
                return _reto_401()

            # Igual que en la API pública: el empresa_id sale de la
            # credencial y nunca de la petición. Es lo único que separa
            # a un cliente de otro.
            g.empresa_id           = clave['empresa_id']
            g.alcances             = set(clave.get('alcances') or [])
            g.proyectos_permitidos = clave.get('proyectos') or None

            if metodo == 'tools/list':
                return _ok(id_, {'tools': [
                    h for h in HERRAMIENTAS
                    if ALCANCES[h['name']] in g.alcances
                ]})

            if metodo != 'tools/call':
                if es_aviso:
                    return Response(status=202)
                return _error(id_, METHOD_NOT_FOUND,
                              f'Método desconocido: {metodo}'), 404

            nombre = params.get('name') or ''
            args   = params.get('arguments') or {}

            if nombre not in EJECUTORES:
                return _error(id_, INVALID_PARAMS,
                              f'No existe la herramienta «{nombre}».'), 400

            if ALCANCES[nombre] not in g.alcances:
                # Mensaje explícito, no un código seco: que el usuario
                # sepa qué pedirle a su administrador.
                return _ok(id_, _texto(
                    f'La clave de API no tiene el alcance '
                    f'`{ALCANCES[nombre]}`, necesario para «{nombre}». '
                    f'Pídele a un administrador de Bitácora una clave que '
                    f'lo incluya.', es_error=True))

            try:
                return _ok(id_, EJECUTORES[nombre](cursor, args))
            except Exception as e:
                import traceback
                print(f'[MCP] Error en {nombre}:')
                traceback.print_exc()
                # Error de herramienta, no de protocolo: el modelo lo lee
                # y puede reintentar de otra forma.
                return _ok(id_, _texto(
                    f'No se pudo completar «{nombre}»: {e}', es_error=True))

    except Exception as e:
        import traceback
        print('[MCP] Error atendiendo la petición:')
        traceback.print_exc()
        return _error(id_, INTERNAL_ERROR, str(e)), 500


@mcp_bp.route('/mcp', methods=['GET'])
def mcp_info():
    """Para quien abra la URL en el navegador a ver qué hay."""
    return jsonify({
        'servidor':  SERVIDOR,
        'protocolo': VERSIONES,
        'uso': ('Servidor MCP de Bitácora. Agrégalo como conector remoto '
                'en tu cliente de IA, con una clave de API de Bitácora en '
                'la cabecera Authorization: Bearer <clave>.'),
    })

"""
agente_graficos.py — Tableros y gráficos para el asistente de Bitácora.

El usuario pide en lenguaje natural («una torta de horas de paro por
causa en el tablero de Mantenimiento») y el agente arma la propuesta.
Igual que con los formularios: NUNCA escribe por su cuenta; entrega una
propuesta y el administrador la confirma.

El `dataset` que se construye aquí tiene exactamente la forma que arma
el modal de analitica_tablero.html. Cualquier diferencia produce un
gráfico que se guarda bien y se dibuja mal, que es el peor de los dos
fallos: nadie lo nota hasta que alguien decide algo mirándolo.
"""

import json

# Ojo: NO se importa agente_formularios aquí arriba. Ese módulo carga
# este al arrancar, así que un import a nivel de módulo cerraría el
# ciclo y la app no levantaría. Los dos helpers que se comparten
# (_clave_nombre, _raiz) se importan dentro de las funciones que los
# usan, igual que campos_para_bi de app.

# ── Vocabulario del tablero ──────────────────────────────────────────

TIPOS_GRAFICO  = {'barras', 'linea', 'dona', 'pareto', 'tarjetas', 'tabla'}
AGREGACIONES   = {'suma', 'promedio', 'conteo'}
GRANULARIDADES = {'dia', 'semana', 'mes'}
PARTES         = {'valor', 'codigo', 'causa'}

TIPOS_NUMERICOS = {'numero', 'moneda', 'porcentaje'}
TIPOS_FECHA     = {'fecha'}

# Qué pide cada tipo. En tabla en vez de repetir la misma cadena de ifs
# en la validación, en los avisos y en las instrucciones del modelo.
REQUISITOS = {
    'barras':   {'valor': True,  'agrupacion': True,  'fecha_eje': False},
    'dona':     {'valor': True,  'agrupacion': True,  'fecha_eje': False},
    'pareto':   {'valor': True,  'agrupacion': True,  'fecha_eje': False},
    'tarjetas': {'valor': True,  'agrupacion': True,  'fecha_eje': False},
    'linea':    {'valor': True,  'agrupacion': False, 'fecha_eje': True},
    'tabla':    {'valor': False, 'agrupacion': False, 'fecha_eje': False},
}

MAX_TABLEROS_CATALOGO = 60
MAX_COLUMNAS_TABLA    = 12
MAX_TITULO            = 120


INSTRUCCIONES_BI = """

TABLEROS Y GRÁFICOS

También armas tableros y gráficos. Las reglas:

13. Un gráfico siempre vive en un tablero. Antes de proponerlo, mira la
lista de tableros al final de estas instrucciones. Si el usuario nombra
uno que existe, úsalo. Si pide uno nuevo, pasa `tablero_nuevo` con el
nombre en vez de `tablero_id`: el tablero y el gráfico se crean juntos.

14. Antes de proponer un gráfico, usa SIEMPRE `ver_campos_grafico` con
el formulario del que saldrán los datos. Te dice qué campo sirve para
medir, cuál para agrupar y cuál es de fecha. Proponer sin mirar produce
gráficos vacíos.

15. Elige el tipo por la pregunta que el usuario quiere responder, no
por lo que suene bonito:
  - `barras`   comparar categorías entre sí.
  - `linea`    cómo evoluciona algo en el tiempo. Necesita campo de fecha.
  - `dona`     repartición de un total entre pocas categorías.
  - `pareto`   qué pocas causas concentran la mayor parte del problema.
  - `tarjetas` una cifra grande por categoría, para ver de lejos.
  - `tabla`    el detalle fila por fila, sin agregar.

16. La medida (`campo_valor`) tiene que ser numérica: número, moneda o
porcentaje. La excepción es `agregacion: conteo`, que cuenta registros y
sirve con cualquier campo. Si el usuario pide «cuántos», es conteo.

17. Para `tabla` no hay medida ni agrupación: pasa las `columnas` que
quiere ver, en el orden en que las quiere.

18. Si quieres cambiar un gráfico que ya existe, primero `ver_tablero`
para ver qué hay y con qué id, y después `proponer_edicion_grafico`. Ahí
mandas sólo lo que cambia: lo demás se conserva.

19. Para crear un tablero vacío o cambiarle el nombre, usa
`proponer_tablero`. Renombrar no afecta los gráficos que contiene.

20. Pon títulos que digan qué se está viendo, no el tipo de gráfico:
«Horas de paro por causa», no «Gráfico de barras 1»."""


# ══════════════════════════════════════════════════════════════════════
#  Catálogo para el prompt
# ══════════════════════════════════════════════════════════════════════

def catalogo_bi(cursor, empresa_id):
    """Tableros de la empresa, para que el modelo los nombre por id."""
    cursor.execute("""
        SELECT t.id, t.nombre, count(v.id)
        FROM tableros_bi t
        LEFT JOIN visualizaciones_bi v ON v.tablero_id = t.id
        WHERE t.empresa_id = %s
        GROUP BY t.id, t.nombre
        ORDER BY t.nombre
        LIMIT %s
    """, (empresa_id, MAX_TABLEROS_CATALOGO))
    filas = cursor.fetchall()

    if not filas:
        return ('\n\nLa empresa todavía no tiene tableros. Si el usuario '
                'pide un gráfico, créalo junto con su tablero usando '
                '`tablero_nuevo`.')

    lineas = '\n'.join(
        f'{f[0]} · {f[1]} ({f[2]} gráfico{"s" if f[2] != 1 else ""})'
        for f in filas)
    return ('\n\nTABLEROS QUE YA EXISTEN — un gráfico nuevo debería ir en '
            'uno de estos si encaja:\n' + lineas)


# ══════════════════════════════════════════════════════════════════════
#  Campos graficables
# ══════════════════════════════════════════════════════════════════════

def _campos_planos(cursor, empresa_id, formulario_id):
    """Campos del formulario aplanados: sueltos y los de grupos repetibles.

    Se apoya en la MISMA función que alimenta /api/bi/campos. Reescribir
    la consulta aquí garantizaría que, tarde o temprano, el agente y el
    modal ofrezcan campos distintos sobre el mismo formulario.
    """
    from app import campos_para_bi

    datos   = campos_para_bi(cursor, empresa_id, formulario_id) or {}
    planos  = []

    for c in datos.get('sueltos', []):
        planos.append({
            'campo_id':  str(c.get('campo_id') or c.get('id')),
            'nombre':    c.get('nombre') or '',
            'tipo':      c.get('tipo') or '',
            'con_valor': bool(c.get('con_valor')),
            'es_grupo':  False,
            'gid':       '',
        })

    for g in datos.get('grupos', []):
        for c in g.get('campos', []):
            planos.append({
                'campo_id':  str(c.get('campo_id') or c.get('id')),
                # El nombre compuesto es el que ve el usuario en el modal;
                # si el modelo lo repite, tiene que resolverse igual.
                'nombre':    f'{g.get("nombre", "")} → {c.get("nombre", "")}',
                'nombre_corto': c.get('nombre') or '',
                'tipo':      c.get('tipo') or '',
                'con_valor': bool(c.get('con_valor')),
                'es_grupo':  True,
                'gid':       g.get('gid') or '',
            })

    return planos


def _buscar_campo(planos, referencia):
    """Resuelve un campo por id o por nombre.

    El modelo manda el id casi siempre, pero cuando el formulario tiene
    muchos campos se le traspapelan y manda el nombre. Rechazarlo por eso
    sólo gasta una vuelta del ciclo.
    """
    from agente_formularios import _clave_nombre, _raiz

    if referencia in (None, '', []):
        return None

    ref = str(referencia).strip()

    for c in planos:
        if c['campo_id'] == ref:
            return c

    clave = _clave_nombre(ref)
    for c in planos:
        if _clave_nombre(c['nombre']) == clave:
            return c
        if _clave_nombre(c.get('nombre_corto', '')) == clave:
            return c

    raiz = _raiz(ref)
    for c in planos:
        if _raiz(c['nombre']) == raiz or _raiz(c.get('nombre_corto', '')) == raiz:
            return c

    return None


def ver_campos_grafico(cursor, empresa_id, formulario_id):
    """Qué se puede medir, agrupar y usar como eje temporal."""
    try:
        formulario_id = int(formulario_id)
    except (TypeError, ValueError):
        return {'error': 'Falta el formulario.'}

    cursor.execute("""
        SELECT nombre FROM formularios
        WHERE id = %s AND empresa_id = %s
    """, (formulario_id, empresa_id))
    fila = cursor.fetchone()
    if not fila:
        return {'error': 'Ese formulario no existe o no es de tu empresa.'}

    campos = []
    for c in _campos_planos(cursor, empresa_id, formulario_id):
        sirve = ['agrupacion']
        if c['tipo'] in TIPOS_NUMERICOS:
            sirve.append('medida')
        if c['tipo'] in TIPOS_FECHA:
            sirve.append('eje_temporal')
        campos.append({
            'campo_id': c['campo_id'],
            'nombre':   c['nombre'],
            'tipo':     c['tipo'],
            'en_grupo_repetible': c['es_grupo'],
            # Sólo los campos con código+causa aceptan parte_agrupacion.
            'tiene_codigo_y_causa': c['con_valor'],
            'sirve_para': sirve,
        })

    return {'formulario_id': formulario_id, 'formulario': fila[0],
            'campos': campos,
            'nota': ('Cualquier campo sirve de medida si la agregación es '
                     'conteo. Para suma o promedio la medida debe ser '
                     'numérica.')}


# ══════════════════════════════════════════════════════════════════════
#  Tableros
# ══════════════════════════════════════════════════════════════════════

def ver_tablero(cursor, empresa_id, tablero_id):
    """Qué gráficos tiene hoy un tablero, con sus ids."""
    try:
        tablero_id = int(tablero_id)
    except (TypeError, ValueError):
        return {'error': 'Falta el tablero.'}

    cursor.execute("""
        SELECT nombre FROM tableros_bi
        WHERE id = %s AND empresa_id = %s
    """, (tablero_id, empresa_id))
    fila = cursor.fetchone()
    if not fila:
        return {'error': 'Ese tablero no existe o no es de tu empresa.'}

    cursor.execute("""
        SELECT id, tipo, titulo, config, posicion
        FROM visualizaciones_bi
        WHERE tablero_id = %s
        ORDER BY posicion ASC, id ASC
    """, (tablero_id,))

    graficos = []
    for r in cursor.fetchall():
        ds = ((r[3] or {}).get('datasets') or [{}])[0]
        graficos.append({
            'visualizacion_id': r[0],
            'tipo':             r[1],
            'titulo':           r[2],
            'formulario_id':    ds.get('formulario_id'),
            'medida':           ds.get('campo_valor_nombre') or '',
            'agregacion':       ds.get('agregacion') or '',
            'agrupado_por':     ds.get('campo_agrupacion_nombre') or '',
            'posicion':         r[4],
        })

    return {'tablero_id': tablero_id, 'nombre': fila[0], 'graficos': graficos}


def validar_tablero(cursor, empresa_id, cruda):
    """Tablero nuevo, o cambio de nombre de uno existente."""
    from agente_formularios import _clave_nombre

    nombre = (cruda.get('nombre') or '').strip()
    if not nombre:
        raise ValueError('El tablero necesita un nombre.')

    tablero_id = cruda.get('tablero_id')
    actual     = None

    if tablero_id:
        try:
            tablero_id = int(tablero_id)
        except (TypeError, ValueError):
            raise ValueError('El tablero a renombrar no es válido.')
        cursor.execute("""
            SELECT nombre FROM tableros_bi
            WHERE id = %s AND empresa_id = %s
        """, (tablero_id, empresa_id))
        fila = cursor.fetchone()
        if not fila:
            raise ValueError('Ese tablero no existe o no es de tu empresa.')
        actual = fila[0]
        if _clave_nombre(actual) == _clave_nombre(nombre):
            raise ValueError(f'El tablero ya se llama «{actual}».')
    else:
        # Un segundo tablero con el mismo nombre no rompe nada, pero
        # deja al usuario sin saber cuál es cuál en la lista.
        cursor.execute("""
            SELECT nombre FROM tableros_bi WHERE empresa_id = %s
        """, (empresa_id,))
        for (otro,) in cursor.fetchall():
            if _clave_nombre(otro) == _clave_nombre(nombre):
                raise ValueError(f'Ya existe un tablero llamado «{otro}». '
                                 f'Usa otro nombre o dime que trabaje sobre '
                                 f'ese.')

    return {
        'tipo':          'tablero',
        'tablero_id':    tablero_id,
        'nombre':        nombre[:MAX_TITULO],
        'nombre_actual': actual,
        'accion':        'renombrar' if tablero_id else 'crear',
    }, []


# ══════════════════════════════════════════════════════════════════════
#  Gráficos
# ══════════════════════════════════════════════════════════════════════

def _resolver_tablero(cursor, empresa_id, cruda, errores):
    """Devuelve (tablero_id, tablero_nuevo, nombre_para_mostrar)."""
    tablero_id    = cruda.get('tablero_id')
    tablero_nuevo = (cruda.get('tablero_nuevo') or '').strip()

    if tablero_id:
        try:
            tablero_id = int(tablero_id)
        except (TypeError, ValueError):
            errores.append('El tablero indicado no es válido.')
            return None, '', ''
        cursor.execute("""
            SELECT nombre FROM tableros_bi
            WHERE id = %s AND empresa_id = %s
        """, (tablero_id, empresa_id))
        fila = cursor.fetchone()
        if not fila:
            errores.append('Ese tablero no existe o no es de tu empresa.')
            return None, '', ''
        return tablero_id, '', fila[0]

    if tablero_nuevo:
        return None, tablero_nuevo[:MAX_TITULO], tablero_nuevo[:MAX_TITULO]

    errores.append('Falta decir en qué tablero va el gráfico: pasa '
                   '`tablero_id` si ya existe, o `tablero_nuevo` con el '
                   'nombre si hay que crearlo.')
    return None, '', ''


def _construir_dataset(cursor, empresa_id, tipo, cruda, base, errores):
    """Arma el dataset con la forma exacta que espera calcular_datos_viz."""
    base = base or {}

    formulario_id = cruda.get('formulario_id') or base.get('formulario_id')
    try:
        formulario_id = int(formulario_id)
    except (TypeError, ValueError):
        errores.append('Falta el formulario del que salen los datos.')
        return None

    cursor.execute("""
        SELECT 1 FROM formularios WHERE id = %s AND empresa_id = %s
    """, (formulario_id, empresa_id))
    if not cursor.fetchone():
        errores.append('Ese formulario no existe o no es de tu empresa.')
        return None

    planos = _campos_planos(cursor, empresa_id, formulario_id)
    if not planos:
        errores.append('Ese formulario no tiene campos que se puedan '
                       'graficar.')
        return None

    pide    = REQUISITOS[tipo]
    es_tabla = tipo == 'tabla'
    es_linea = tipo == 'linea'

    agregacion = (cruda.get('agregacion') or base.get('agregacion')
                  or 'suma').strip()
    if agregacion not in AGREGACIONES:
        errores.append(f'La agregación «{agregacion}» no existe. Usa '
                       f'suma, promedio o conteo.')
        agregacion = 'suma'

    def resolver(clave_cruda, clave_base, etiqueta, requerido):
        ref = cruda.get(clave_cruda)
        if ref in (None, ''):
            ref = base.get(clave_base)
        if ref in (None, ''):
            if requerido:
                errores.append(f'Falta {etiqueta}.')
            return None
        campo = _buscar_campo(planos, ref)
        if campo is None:
            errores.append(f'«{ref}» no es un campo de este formulario. '
                           f'Usa `ver_campos_grafico` para ver los que hay.')
        return campo

    # ── Medida ──
    valor = None
    if not es_tabla:
        valor = resolver('campo_valor', 'campo_valor', 'el campo a medir',
                         pide['valor'])
        if valor and agregacion != 'conteo' and valor['tipo'] not in TIPOS_NUMERICOS:
            errores.append(f'«{valor["nombre"]}» es de tipo {valor["tipo"]} '
                           f'y no se puede sumar ni promediar. Elige un '
                           f'campo numérico, o usa agregacion: conteo.')

    # ── Agrupación ──
    agrupa = None
    if pide['agrupacion']:
        agrupa = resolver('campo_agrupacion', 'campo_agrupacion',
                          'el campo por el que agrupar', True)

    parte = (cruda.get('parte_agrupacion')
             or base.get('parte_agrupacion') or 'valor')
    if parte not in PARTES:
        parte = 'valor'
    if parte != 'valor' and agrupa and not agrupa['con_valor']:
        errores.append(f'«{agrupa["nombre"]}» no tiene código y causa por '
                       f'separado; usa parte_agrupacion: valor.')
        parte = 'valor'

    # ── Serie (barras agrupadas) ──
    serie = None
    if tipo == 'barras':
        serie = resolver('campo_serie', 'campo_serie', 'la serie', False)

    # ── Eje temporal ──
    fecha_eje    = None
    granularidad = (cruda.get('granularidad') or base.get('granularidad')
                    or 'mes')
    if es_linea:
        fecha_eje = resolver('campo_fecha_eje', 'campo_fecha_eje',
                             'el campo de fecha para el eje X', True)
        if fecha_eje and fecha_eje['tipo'] not in TIPOS_FECHA:
            errores.append(f'«{fecha_eje["nombre"]}» no es un campo de '
                           f'fecha, así que no sirve de eje temporal.')
        if granularidad not in GRANULARIDADES:
            errores.append(f'La granularidad «{granularidad}» no existe. '
                           f'Usa dia, semana o mes.')
            granularidad = 'mes'

    # ── Filtro de fecha (opcional, cualquier tipo) ──
    filtro_fecha = resolver('campo_fecha_filtro', 'campo_fecha_id',
                            'el campo de fecha', False)

    # ── Columnas (tabla) ──
    columnas = []
    if es_tabla:
        pedidas = cruda.get('columnas')
        if pedidas is None:
            columnas = base.get('columnas') or []
        else:
            for ref in pedidas[:MAX_COLUMNAS_TABLA]:
                c = _buscar_campo(planos, ref)
                if c is None:
                    errores.append(f'La columna «{ref}» no es un campo de '
                                   f'este formulario.')
                    continue
                columnas.append({
                    'campo_id':     c['campo_id'],
                    'campo_nombre': c.get('nombre_corto') or c['nombre'],
                    'campo_tipo':   c['tipo'],
                    'es_grupo':     c['es_grupo'],
                    'gid':          c['gid'],
                })
        if not columnas:
            errores.append('Una tabla necesita al menos una columna.')

    if errores:
        return None

    # Las llaves y el orden replican lo que arma guardarViz() en
    # analitica_tablero.html. No reordenar por gusto: el modal lee este
    # mismo dataset cuando el usuario abre el gráfico para editarlo.
    return {
        'formulario_id':           formulario_id,
        'campo_valor':             valor['campo_id'] if valor else '',
        'campo_valor_nombre':      valor['nombre'] if valor else '',
        'campo_agrupacion':        agrupa['campo_id'] if agrupa else '',
        'campo_agrupacion_nombre': agrupa['nombre'] if agrupa else '',
        'parte_agrupacion':        parte if agrupa else 'valor',
        'es_agrupado':             bool(serie),
        'campo_serie':             serie['campo_id'] if serie else '',
        'campo_serie_nombre':      serie['nombre'] if serie else '',
        'es_tabla':                es_tabla,
        'columnas':                columnas,
        'agregacion':              agregacion,
        'es_grupo':                bool(valor and valor['es_grupo']),
        'gid':                     valor['gid'] if valor else '',
        'campo_fecha_id':          filtro_fecha['campo_id'] if filtro_fecha else '',
        'es_temporal':             es_linea,
        'granularidad':            granularidad if es_linea else '',
        'campo_fecha_eje':         fecha_eje['campo_id'] if fecha_eje else '',
        'campo_fecha_eje_nombre':  fecha_eje['nombre'] if fecha_eje else '',
        'titulo_eje_x':            (cruda.get('titulo_eje_x')
                                    or base.get('titulo_eje_x') or '').strip(),
        'titulo_eje_y':            (cruda.get('titulo_eje_y')
                                    or base.get('titulo_eje_y') or '').strip(),
        'mostrar_ejes':            base.get('mostrar_ejes', True),
    }


def validar_grafico(cursor, empresa_id, cruda):
    """Gráfico nuevo en un tablero existente o en uno por crear."""
    errores, avisos = [], []

    tipo = (cruda.get('tipo') or '').strip()
    if tipo not in TIPOS_GRAFICO:
        raise ValueError(f'El tipo «{tipo}» no existe. Usa uno de: '
                         + ', '.join(sorted(TIPOS_GRAFICO)) + '.')

    titulo = (cruda.get('titulo') or '').strip()
    if not titulo:
        errores.append('El gráfico necesita un título.')

    tablero_id, tablero_nuevo, tablero_nombre = _resolver_tablero(
        cursor, empresa_id, cruda, errores)

    dataset = _construir_dataset(cursor, empresa_id, tipo, cruda, None, errores)

    if errores:
        raise ValueError(' '.join(errores))

    if tipo == 'dona' and dataset['agregacion'] == 'promedio':
        avisos.append('En una dona el promedio se lee mal: el centro '
                      'muestra la media de las categorías, no un total.')
    if tablero_nuevo:
        avisos.append(f'Se creará también el tablero «{tablero_nuevo}».')

    return {
        'tipo':            'grafico',
        'tablero_id':      tablero_id,
        'tablero_nuevo':   tablero_nuevo,
        'tablero_nombre':  tablero_nombre,
        'tipo_grafico':    tipo,
        'titulo':          titulo[:MAX_TITULO],
        'config':          {'datasets': [dataset]},
        'resumen':         _resumen(tipo, dataset),
    }, avisos


def validar_edicion_grafico(cursor, empresa_id, cruda):
    """Cambio sobre un gráfico que ya existe. Sólo lo que venga cambia."""
    errores, avisos = [], []

    try:
        viz_id = int(cruda.get('visualizacion_id'))
    except (TypeError, ValueError):
        raise ValueError('Falta el gráfico a editar.')

    cursor.execute("""
        SELECT v.id, v.tipo, v.titulo, v.config, t.id, t.nombre
        FROM visualizaciones_bi v
        JOIN tableros_bi t ON t.id = v.tablero_id
        WHERE v.id = %s AND t.empresa_id = %s
    """, (viz_id, empresa_id))
    fila = cursor.fetchone()
    if not fila:
        raise ValueError('Ese gráfico no existe o no es de tu empresa.')

    base = ((fila[3] or {}).get('datasets') or [{}])[0]

    tipo = (cruda.get('tipo') or fila[1] or '').strip()
    if tipo not in TIPOS_GRAFICO:
        raise ValueError(f'El tipo «{tipo}» no existe.')

    # Cambiar de tipo cambia qué campos hacen falta: una línea necesita
    # eje de fecha que unas barras no tenían. Se avisa en vez de dejar
    # que el gráfico salga vacío.
    if tipo != fila[1]:
        avisos.append(f'El gráfico pasa de {fila[1]} a {tipo}.')

    titulo  = (cruda.get('titulo') or fila[2] or '').strip()
    dataset = _construir_dataset(cursor, empresa_id, tipo, cruda, base, errores)

    if errores:
        raise ValueError(' '.join(errores))

    return {
        'tipo':             'editar_grafico',
        'visualizacion_id': viz_id,
        'tablero_id':       fila[4],
        'tablero_nombre':   fila[5],
        'tipo_grafico':     tipo,
        'tipo_anterior':    fila[1],
        'titulo':           titulo[:MAX_TITULO],
        'titulo_anterior':  fila[2],
        'config':           {'datasets': [dataset]},
        'resumen':          _resumen(tipo, dataset),
    }, avisos


def _resumen(tipo, ds):
    """Una línea legible de lo que el gráfico va a mostrar.

    Es lo que el usuario lee antes de confirmar; sin esto tendría que
    interpretar un JSON para saber si el agente entendió bien.
    """
    if tipo == 'tabla':
        nombres = ', '.join(c['campo_nombre'] for c in ds['columnas'])
        return f'Tabla con las columnas: {nombres}.'

    agg = {'suma': 'Suma', 'promedio': 'Promedio',
           'conteo': 'Conteo'}.get(ds['agregacion'], 'Suma')
    medida = ds['campo_valor_nombre'] or 'valor'

    if tipo == 'linea':
        gran = {'dia': 'por día', 'semana': 'por semana',
                'mes': 'por mes'}.get(ds['granularidad'], '')
        return (f'{agg} de {medida} a lo largo de '
                f'{ds["campo_fecha_eje_nombre"]} {gran}.')

    texto = f'{agg} de {medida} por {ds["campo_agrupacion_nombre"]}'
    if ds['es_agrupado']:
        texto += f', separado por {ds["campo_serie_nombre"]}'
    return texto + '.'


# ══════════════════════════════════════════════════════════════════════
#  Despacho desde el agente
# ══════════════════════════════════════════════════════════════════════

HERRAMIENTAS_BI = [
    {
        'type': 'function',
        'function': {
            'name': 'ver_campos_grafico',
            'description': ('Campos de un formulario que se pueden graficar, '
                            'y para qué sirve cada uno. Úsala SIEMPRE antes '
                            'de proponer un gráfico.'),
            'parameters': {
                'type': 'object',
                'properties': {'formulario_id': {'type': 'integer'}},
                'required': ['formulario_id'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'ver_tablero',
            'description': ('Qué gráficos tiene hoy un tablero, con el id de '
                            'cada uno. Úsala antes de editar uno.'),
            'parameters': {
                'type': 'object',
                'properties': {'tablero_id': {'type': 'integer'}},
                'required': ['tablero_id'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'proponer_tablero',
            'description': ('Crea un tablero vacío, o le cambia el nombre a '
                            'uno existente si mandas tablero_id.'),
            'parameters': {
                'type': 'object',
                'properties': {
                    'nombre':     {'type': 'string'},
                    'tablero_id': {'type': 'integer',
                                   'description': 'Sólo para renombrar'},
                },
                'required': ['nombre'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'proponer_grafico',
            'description': ('Entrega un gráfico nuevo para un tablero. Pasa '
                            'tablero_id si el tablero existe, o '
                            'tablero_nuevo con el nombre si hay que crearlo.'),
            'parameters': {
                'type': 'object',
                'properties': {
                    'tablero_id':    {'type': 'integer'},
                    'tablero_nuevo': {'type': 'string'},
                    'titulo':        {'type': 'string'},
                    'tipo':          {'type': 'string',
                                      'enum': sorted(TIPOS_GRAFICO)},
                    'formulario_id': {'type': 'integer'},
                    'campo_valor': {
                        'type': 'string',
                        'description': ('Id o nombre del campo a medir. '
                                        'Numérico salvo con conteo. No '
                                        'aplica para tabla.')},
                    'agregacion':  {'type': 'string',
                                    'enum': sorted(AGREGACIONES)},
                    'campo_agrupacion': {
                        'type': 'string',
                        'description': ('Id o nombre del campo por el que se '
                                        'agrupa. No aplica en linea ni '
                                        'tabla.')},
                    'parte_agrupacion': {'type': 'string',
                                         'enum': sorted(PARTES)},
                    'campo_serie': {
                        'type': 'string',
                        'description': ('Sólo barras: segundo campo para '
                                        'barras agrupadas.')},
                    'campo_fecha_eje': {
                        'type': 'string',
                        'description': 'Sólo linea: campo de fecha del eje X.'},
                    'granularidad': {'type': 'string',
                                     'enum': sorted(GRANULARIDADES)},
                    'campo_fecha_filtro': {
                        'type': 'string',
                        'description': ('Campo de fecha al que se aplican los '
                                        'filtros del tablero. Opcional.')},
                    'columnas': {
                        'type': 'array',
                        'items': {'type': 'string'},
                        'description': ('Sólo tabla: ids o nombres de las '
                                        'columnas, en orden.')},
                    'titulo_eje_x': {'type': 'string',
                                     'description': 'Vacío = automático'},
                    'titulo_eje_y': {'type': 'string',
                                     'description': 'Vacío = automático'},
                },
                'required': ['titulo', 'tipo', 'formulario_id'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'proponer_edicion_grafico',
            'description': ('Cambia un gráfico que ya existe. Manda sólo lo '
                            'que cambia; el resto se conserva.'),
            'parameters': {
                'type': 'object',
                'properties': {
                    'visualizacion_id':  {'type': 'integer'},
                    'titulo':            {'type': 'string'},
                    'tipo':              {'type': 'string',
                                          'enum': sorted(TIPOS_GRAFICO)},
                    'formulario_id':     {'type': 'integer'},
                    'campo_valor':       {'type': 'string'},
                    'agregacion':        {'type': 'string',
                                          'enum': sorted(AGREGACIONES)},
                    'campo_agrupacion':  {'type': 'string'},
                    'parte_agrupacion':  {'type': 'string',
                                          'enum': sorted(PARTES)},
                    'campo_serie':       {'type': 'string'},
                    'campo_fecha_eje':   {'type': 'string'},
                    'granularidad':      {'type': 'string',
                                          'enum': sorted(GRANULARIDADES)},
                    'campo_fecha_filtro': {'type': 'string'},
                    'columnas': {'type': 'array', 'items': {'type': 'string'}},
                    'titulo_eje_x':      {'type': 'string'},
                    'titulo_eje_y':      {'type': 'string'},
                },
                'required': ['visualizacion_id'],
            },
        },
    },
]

NOMBRES = {h['function']['name'] for h in HERRAMIENTAS_BI}


def ejecutar(cursor, empresa_id, nombre, args):
    """Atiende una herramienta de BI.

    Devuelve ('tool', payload) para las de consulta, o
    ('propuesta', texto, propuesta, avisos) para las que proponen —con
    propuesta None si la validación falló—. None si la herramienta no es
    de este módulo.
    """
    if nombre not in NOMBRES:
        return None

    if nombre == 'ver_campos_grafico':
        return 'tool', ver_campos_grafico(cursor, empresa_id,
                                          args.get('formulario_id'))

    if nombre == 'ver_tablero':
        return 'tool', ver_tablero(cursor, empresa_id, args.get('tablero_id'))

    try:
        if nombre == 'proponer_tablero':
            propuesta, avisos = validar_tablero(cursor, empresa_id, args)
            if propuesta['accion'] == 'renombrar':
                texto = (f'Te propongo renombrar «{propuesta["nombre_actual"]}» '
                         f'a «{propuesta["nombre"]}».')
            else:
                texto = f'Te propongo el tablero «{propuesta["nombre"]}».'

        elif nombre == 'proponer_grafico':
            propuesta, avisos = validar_grafico(cursor, empresa_id, args)
            texto = (f'Te propongo «{propuesta["titulo"]}» en '
                     f'«{propuesta["tablero_nombre"]}». '
                     f'{propuesta["resumen"]}')

        else:   # proponer_edicion_grafico
            propuesta, avisos = validar_edicion_grafico(cursor, empresa_id,
                                                        args)
            texto = (f'Te propongo este cambio en '
                     f'«{propuesta["titulo_anterior"]}». '
                     f'{propuesta["resumen"]}')

    except ValueError as e:
        return 'propuesta', str(e), None, []

    return 'propuesta', texto, propuesta, avisos


# ══════════════════════════════════════════════════════════════════════
#  Creación confirmada
# ══════════════════════════════════════════════════════════════════════

def crear(cursor, empresa_id, user_id, propuesta):
    """Escribe lo que el usuario confirmó. None si no es cosa de este módulo.

    No se usa POST /api/bi/tableros/<id>/visualizaciones a propósito: ese
    endpoint borra todas las visualizaciones y reinserta las que le
    manden, así que desde aquí borraría los gráficos que el usuario armó
    a mano en el tablero.
    """
    tipo = propuesta.get('tipo')

    if tipo == 'tablero':
        if propuesta.get('tablero_id'):
            cursor.execute("""
                UPDATE tableros_bi SET nombre = %s
                WHERE id = %s AND empresa_id = %s
            """, (propuesta['nombre'], propuesta['tablero_id'], empresa_id))
            return {'tipo': 'tablero', 'tablero_id': propuesta['tablero_id']}

        cursor.execute("""
            INSERT INTO tableros_bi (empresa_id, nombre)
            VALUES (%s, %s) RETURNING id
        """, (empresa_id, propuesta['nombre']))
        return {'tipo': 'tablero', 'tablero_id': cursor.fetchone()[0]}

    if tipo == 'grafico':
        tablero_id = propuesta.get('tablero_id')

        if not tablero_id:
            cursor.execute("""
                INSERT INTO tableros_bi (empresa_id, nombre)
                VALUES (%s, %s) RETURNING id
            """, (empresa_id, propuesta['tablero_nuevo']))
            tablero_id = cursor.fetchone()[0]
        else:
            # Se revalida: entre la propuesta y la confirmación alguien
            # pudo borrar el tablero desde Analítica.
            cursor.execute("""
                SELECT 1 FROM tableros_bi WHERE id = %s AND empresa_id = %s
            """, (tablero_id, empresa_id))
            if not cursor.fetchone():
                raise ValueError('Ese tablero ya no existe.')

        cursor.execute("""
            SELECT coalesce(max(posicion), -1) + 1
            FROM visualizaciones_bi WHERE tablero_id = %s
        """, (tablero_id,))
        posicion = cursor.fetchone()[0]

        cursor.execute("""
            INSERT INTO visualizaciones_bi
                (tablero_id, tipo, titulo, config, posicion)
            VALUES (%s, %s, %s, %s::jsonb, %s)
            RETURNING id
        """, (tablero_id, propuesta['tipo_grafico'], propuesta['titulo'],
              json.dumps(propuesta['config']), posicion))

        return {'tipo': 'grafico', 'tablero_id': tablero_id,
                'visualizacion_id': cursor.fetchone()[0]}

    if tipo == 'editar_grafico':
        cursor.execute("""
            UPDATE visualizaciones_bi v
            SET tipo = %s, titulo = %s, config = %s::jsonb
            FROM tableros_bi t
            WHERE v.id = %s AND t.id = v.tablero_id AND t.empresa_id = %s
            RETURNING v.id
        """, (propuesta['tipo_grafico'], propuesta['titulo'],
              json.dumps(propuesta['config']),
              propuesta['visualizacion_id'], empresa_id))
        if not cursor.fetchone():
            raise ValueError('Ese gráfico ya no existe.')

        return {'tipo': 'grafico', 'tablero_id': propuesta['tablero_id'],
                'visualizacion_id': propuesta['visualizacion_id']}

    return None
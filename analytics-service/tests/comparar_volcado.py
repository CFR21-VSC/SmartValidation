"""Compara la salida COMPLETA del motor (`/analyze` y `/coherence-pack`) entre dos versiones del codigo.

Se usa en las migraciones del motor ("la salida sobre todos los fixtures queda identica"). No es una prueba de
pytest: es un script que se corre a mano.

    python tests/comparar_volcado.py <commit-base>            # compara el codigo de ese commit con el actual
    python tests/comparar_volcado.py <commit-base> --ver 20   # muestra hasta 20 diferencias (por defecto 10)
    python tests/comparar_volcado.py <commit-base> --rutas    # solo cuenta las diferencias por ruta (sin indices)
    python tests/comparar_volcado.py <commit-base> --ignorar coherenciaPaquete  # no cuenta las que contengan ese texto

Como funciona: extrae `analytics-service/app` del commit con `git archive` a una carpeta temporal, corre el motor
de esa copia y el actual (cada uno en su proceso, con `python -I`) sobre el mismo corpus y compara los JSON.

Corpus: los fixtures de SMART_Validation/tests/fixtures (el paquete DRP completo con claves en minuscula y en
mayuscula; el paquete LIMS (FRS + DS); el EVRA; y cada documento solo) y los casos dorados (tests/dorados).
`/coherence-pack` se corre con generatingFor = vacio, URS, RA, PIQ, POQ, IOQ, FRS, MTR, PPQ.
El resultado de cada pedido es (estado HTTP, cuerpo); los pedidos que fallan se comparan igual.
"""
import glob
import json
import os
import re
import subprocess
import sys
import tempfile

_AQUI = os.path.dirname(os.path.abspath(__file__))
_SERVICIO = os.path.dirname(_AQUI)
_FIXTURES = os.path.normpath(os.path.join(_SERVICIO, '..', 'SMART_Validation', 'tests', 'fixtures'))
_DORADOS = os.path.join(_AQUI, 'dorados')
GENERATING_FOR = ('', 'URS', 'RA', 'PIQ', 'POQ', 'IOQ', 'FRS', 'MTR', 'PPQ')


def corpus() -> dict:
    """{nombre: documents} con todos los paquetes a medir."""
    docs = {}
    for ruta in sorted(glob.glob(os.path.join(_FIXTURES, '*.json'))):
        base = os.path.basename(ruta)[:-5]
        with open(ruta, encoding='utf-8') as fh:
            docs[base] = json.load(fh)
    paquetes = {}
    drp = {os.path.basename(k).split('-')[0]: v for k, v in docs.items() if k.endswith('-drp-sis-001')}
    paquetes['drp-minuscula'] = {k.lower(): v for k, v in drp.items()}
    paquetes['drp-mayuscula'] = {k.upper(): v for k, v in drp.items()}
    paquetes['lims'] = {'frs': docs.get('frs-lims-medicorp', {}), 'ds': docs.get('ds-lims-medicorp', {})}
    paquetes['evra'] = {'evra': docs.get('evra-planilla-estabilidad', {})}
    for k, v in docs.items():
        paquetes['solo-' + k] = {k.split('-')[0]: v}
    for carpeta in sorted(glob.glob(os.path.join(_DORADOS, '*', 'paquete.json'))):
        with open(carpeta, encoding='utf-8') as fh:
            p = json.load(fh)
        paquetes['dorado-' + os.path.basename(os.path.dirname(carpeta))] = p.get('documents', {})
    return paquetes


def volcar(servicio: str) -> dict:
    """Corre el motor que vive en `servicio` (carpeta que contiene `app/`) sobre el corpus."""
    sys.path.insert(0, servicio)
    from app import motor   # noqa: E402
    salida = {}
    for nombre, documents in corpus().items():
        cuerpo = {'projectId': 'P', 'documents': documents}
        salida[f'{nombre}|analyze'] = list(motor.responder('POST', '/analyze', cuerpo))
        for para in GENERATING_FOR:
            salida[f'{nombre}|pack|{para}'] = list(motor.responder('POST', '/coherence-pack',
                                                                     dict(cuerpo, generatingFor=para)))
    return salida


def _diferencias(a, b, ruta='') -> list:
    if type(a) is not type(b):
        return [f'{ruta}: {json.dumps(a, ensure_ascii=False)[:120]} -> {json.dumps(b, ensure_ascii=False)[:120]}']
    if isinstance(a, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k not in a:
                out.append(f'{ruta}/{k}: (no estaba) -> {json.dumps(b[k], ensure_ascii=False)[:120]}')
            elif k not in b:
                out.append(f'{ruta}/{k}: {json.dumps(a[k], ensure_ascii=False)[:120]} -> (ya no esta)')
            else:
                out.extend(_diferencias(a[k], b[k], f'{ruta}/{k}'))
        return out
    if isinstance(a, list):
        if len(a) != len(b):
            return [f'{ruta}: {len(a)} elementos -> {len(b)} elementos']
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in _diferencias(x, y, f'{ruta}[{i}]')]
    return [] if a == b else [f'{ruta}: {json.dumps(a, ensure_ascii=False)[:120]} -> {json.dumps(b, ensure_ascii=False)[:120]}']


def _volcar_en_proceso(servicio: str, destino: str) -> None:
    subprocess.run([sys.executable, '-I', os.path.abspath(__file__), '--volcar', servicio, destino], check=True)


def main(argv: list) -> int:
    if len(argv) >= 4 and argv[1] == '--volcar':
        with open(argv[3], 'w', encoding='utf-8') as fh:
            json.dump(volcar(argv[2]), fh, ensure_ascii=False, sort_keys=True)
        return 0
    if len(argv) < 2:
        print(__doc__)
        return 2
    commit = argv[1]
    ver = int(argv[argv.index('--ver') + 1]) if '--ver' in argv else 10
    ignorar = [argv[i + 1] for i, x in enumerate(argv[:-1]) if x == '--ignorar']
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    with tempfile.TemporaryDirectory() as tmp:
        raiz = os.path.dirname(_SERVICIO)
        tar = os.path.join(tmp, 'base.tar')
        subprocess.run(['git', '-C', raiz, 'archive', '-o', tar, commit, 'analytics-service/app'], check=True)
        subprocess.run(['tar', '-xf', tar, '-C', tmp], check=True)
        viejo, nuevo = os.path.join(tmp, 'viejo.json'), os.path.join(tmp, 'nuevo.json')
        _volcar_en_proceso(os.path.join(tmp, 'analytics-service'), viejo)
        _volcar_en_proceso(_SERVICIO, nuevo)
        with open(viejo, encoding='utf-8') as fa, open(nuevo, encoding='utf-8') as fb:
            a, b = json.load(fa), json.load(fb)
    difs = {k: [d for d in _diferencias(a[k], b.get(k)) if not any(x in d for x in ignorar)]
            for k in sorted(a) if a[k] != b.get(k)}
    difs = {k: v for k, v in difs.items() if v}
    print(f'{len(a)} pedidos comparados; {len(difs)} distintos.')
    if '--rutas' in argv:
        rutas: dict = {}
        for v in difs.values():
            for d in v:
                r = re.sub(r'\[\d+\]', '[]', d.split(':')[0])
                rutas[r] = rutas.get(r, 0) + 1
        for r, n in sorted(rutas.items()):
            print(f'  {n:4d}  {r}')
        return 1 if difs else 0
    for k in list(difs)[:ver]:
        print(f'- {k}')
        for d in difs[k][:5]:
            print(f'    {d}')
    return 1 if difs else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))

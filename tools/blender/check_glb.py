"""Structural GLB check without extra packages (task 09): header and chunk layout, buffer views inside the binary chunk,
accessor ranges inside their views, material/mesh/node references, image data, and the node names and extras the web
view needs (boiler-<i>, boiler-<i>__<Part>, plant_unit/plant_part tags). It does not replace the Khronos glTF-Validator.

  python tools/blender/check_glb.py <file.glb> [...]
"""
import json, re, struct, sys

SIZES = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}
BYTES = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}


def check(path):
    data = open(path, 'rb').read()
    errors = []
    magic, version, length = struct.unpack_from('<4sII', data, 0)
    if magic != b'glTF' or version != 2 or length != len(data):
        errors.append('header')
    jlen, jtype = struct.unpack_from('<I4s', data, 12)
    doc = json.loads(data[20:20 + jlen])
    off = 20 + jlen
    blen, btype = struct.unpack_from('<I4s', data, off)
    if jtype != b'JSON' or btype != b'BIN\x00':
        errors.append('chunk types')
    if doc['buffers'][0]['byteLength'] > blen:
        errors.append('buffer longer than BIN chunk')
    for i, v in enumerate(doc.get('bufferViews', [])):
        if v.get('byteOffset', 0) + v['byteLength'] > doc['buffers'][v['buffer']]['byteLength']:
            errors.append(f'bufferView {i} out of range')
    for i, a in enumerate(doc.get('accessors', [])):
        v = doc['bufferViews'][a['bufferView']]
        need = a.get('byteOffset', 0) + a['count'] * SIZES[a['type']] * BYTES[a['componentType']]
        if need > v['byteLength']:
            errors.append(f'accessor {i} out of range')
        if a['type'] == 'VEC3' and a.get('min') is None and a.get('componentType') == 5126 and 'POSITION' in json.dumps(a):
            errors.append(f'accessor {i} without min/max')
    nm = len(doc.get('materials', []))
    for i, m in enumerate(doc.get('meshes', [])):
        for p in m['primitives']:
            if p.get('material', 0) >= nm:
                errors.append(f'mesh {i} material ref')
            if 'POSITION' not in p['attributes']:
                errors.append(f'mesh {i} no POSITION')
    for i, n in enumerate(doc.get('nodes', [])):
        if n.get('mesh', 0) >= len(doc.get('meshes', [])) or any(c >= len(doc['nodes']) for c in n.get('children', [])):
            errors.append(f'node {i} ref')
    for i, img in enumerate(doc.get('images', [])):
        if 'bufferView' not in img and 'uri' not in img:
            errors.append(f'image {i} has no data')
    names = {n.get('name', ''): n for n in doc.get('nodes', [])}
    boilers = sorted(k for k in names if re.fullmatch(r'boiler-\d+', k))
    for b in boilers:
        if names[b].get('extras', {}).get('plant_kind') != 'boiler':
            errors.append(f'{b} missing plant_kind')
        if f'{b}__Anchor_Label' not in names:
            errors.append(f'{b}__Anchor_Label missing')
        parts = [k for k in names if k.startswith(b + '__') and names[k].get('extras', {}).get('plant_part')]
        if not parts:
            errors.append(f'{b} has no tagged parts')
    tris = sum(doc['accessors'][p['indices']]['count'] // 3 for m in doc['meshes'] for p in m['primitives'] if 'indices' in p)
    parts = sorted({n.get('extras', {}).get('plant_part') for n in doc.get('nodes', []) if n.get('extras', {}).get('plant_part')})
    return {'parts': parts, 'file': path.replace('\\', '/').split('/src/v2/')[-1], 'bytes': len(data), 'errors': errors, 'boilers': len(boilers),
            'nodes': len(doc['nodes']), 'meshes': len(doc['meshes']), 'materials': nm, 'images': len(doc.get('images', [])),
            'triangles': tris, 'generator': doc.get('asset', {}).get('generator')}


if __name__ == '__main__':
    out = [check(p) for p in sys.argv[1:]]
    print(json.dumps(out, indent=1, ensure_ascii=False))
    sys.exit(1 if any(r['errors'] for r in out) else 0)

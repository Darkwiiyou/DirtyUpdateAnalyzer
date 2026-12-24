"""Index explicit declarations and references without assuming a loader's precedence."""
from collections import defaultdict
from pathlib import Path, PurePosixPath
import struct
import tomllib


def leaves(value, field=()):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from leaves(child, (*field, key))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from leaves(child, (*field, i))
    else:
        yield field, value


class Index:
    def __init__(self):
        self.nodes = defaultdict(list)
        self.edges = []
        self.warnings = []
        self.providers = {}
        self.game_paths = set()

    def declare(self, key, origin, file, field=(), **details):
        self.nodes[key].append(dict(provider=origin, file=file, field=list(field), **details))

    def link(self, source, target, origin, file, field, relation):
        self.edges.append(dict(source=source, target=target, provider=origin, file=file,
                               field=list(field), relation=relation, evidence_class=(
                                   "candidate key match" if relation=="shipment by matching station key" else "verified declaration")))

    def asset(self, path, origin, file, config=None):
        asset = 'asset:' + path
        self.declare(asset, origin, file)
        if origin == 'game':
            self.game_paths.add(path)
        def declare(key, field, **details):
            self.declare(key, origin, file, field, **details)
            self.link(key, asset, origin, file, field, 'defined in')
        def link(source, target, field, relation):
            self.link(source, target, origin, file, field, relation)
        if path.startswith('machines/') and path.count('.') == 1 and path.endswith('.toml'):
            declare('item:' + PurePosixPath(path).stem, ())
        if not isinstance(config, dict):
            return
        if path.startswith('sites/') and 'site' in config:
            declare('site:' + PurePosixPath(path).stem, ('site',), name=config.get('name'))
        for i, row in enumerate(config.get('item', []) if isinstance(config.get('item'),list) else []):
            if isinstance(row,dict) and isinstance(row.get('id'),str):
                key = 'item:' + row['id']
                declare(key, ('item', i, 'id'), name=config.get('name'))
                if isinstance(row.get('file'),str):
                    link(key,'asset:'+str(PurePosixPath(path).parent/row['file']),('item',i,'file'),'vehicle definition')
        if path.startswith('machines/') and isinstance(config.get('mesh'),dict):
            for part,settings in config.items():
                if part in ('bucket','claw','hammer','tiltrotator','coupler','blade','forks') and isinstance(settings,dict):
                    key='attachment:'+PurePosixPath(path).stem+'/'+part
                    declare(key,(part,))
                    link(asset,key,(part,),'machine component')
                    if isinstance(settings.get('mesh'),str):
                        link(key,'asset:'+str(PurePosixPath(path).parent/settings['mesh']),(part,'mesh'),'component model')
        manifest=config.get('mod',config)
        if PurePosixPath(path).name=='mod.toml' and isinstance(manifest,dict) and isinstance(manifest.get('id'),str):
            declare('mod:'+manifest['id'],('mod','id') if 'mod' in config else ('id',),name=manifest.get('name'))
        for i,row in enumerate(config.get('catalog',[])):
            if isinstance(row,dict) and isinstance(row.get('name'),str):
                key='shop:'+row['name']
                declare(key,('catalog',i),name=row.get('display'),price=row.get('price'))
                for field in ('class','carried','voice'):
                    if isinstance(row.get(field),str):
                        link(key,'item:'+row[field],('catalog',i,field),'catalog '+field)
        if path == 'shop.toml':
            for key, row in config.items():
                if isinstance(row, dict) and 'price' in row:
                    declare('shop:'+key,(key,),price=row['price'])
                    link('shop:'+key,'delivery:'+key,(key,), 'shipment by matching station key')
        if path == 'ship.toml':
            for key, items in config.get('items',{}).items():
                declare('delivery:'+key,('items',key))
                for i, item in enumerate(items):
                    link('delivery:'+key,'item:'+item,('items',key,i),'delivers')
        for i, mat in enumerate(config.get('material',[]) if isinstance(config.get('material'),list) else []):
            if isinstance(mat,dict) and isinstance(mat.get('name'),str):
                declare('material:'+mat['name'],('material',i),settings=mat)
        screen = config.get('screen',{})
        for feed, outputs in (screen.get('split',{}) if isinstance(screen,dict) else {}).items():
            key = 'recipe:'+PurePosixPath(path).stem+'/'+feed
            declare(key,('screen','split',feed))
            link(asset,key,('screen','split',feed),'machine recipe')
            link(key,'material:'+feed,('screen','split',feed),'input')
            for role in ('overs','fines'):
                if isinstance(outputs.get(role),str):
                    link(key,'material:'+outputs[role],('screen','split',feed,role),role)
        for i, body in enumerate(config.get('body',[]) if isinstance(config.get('body'),list) else []):
            if isinstance(body,dict) and isinstance(body.get('name'),str):
                part='body:'+path+'#'+body['name']
                node_field='part' if 'model' in config else 'mesh'
                node=body.get(node_field)
                declare(part,('body',i,'name'),mesh_part=node)
                link(asset,part,('body',i,'name'),'declares rigid body')
                model=config.get('model',config.get('mesh',{}))
                if isinstance(node,str) and isinstance(model,dict) and isinstance(model.get('file'),str):
                    model_path=str(PurePosixPath(path).parent/model['file'])
                    link(part,'model node:'+model_path+'#'+node,('body',i,node_field),'bound model node')
        for field, value in leaves(config):
            if not isinstance(value,str) or not field:
                continue
            last=field[-1]
            if (last=='file' or last=='mesh' and value.endswith('.mesh')) and (len(field)<2 or field[0]!='item'):
                target = str(PurePosixPath(path).parent/value) if '/' not in value else value
                link(asset,'asset:'+target,field,'file reference')
            elif last=='material' or ('materials' in field and isinstance(last,int)):
                link(asset,'material:'+value,field,'material reference')
            elif last in ('child','parent','body') and isinstance(config.get('body'),list):
                link(asset,'body:'+path+'#'+value,field,'body reference')
            elif field[0]=='loadout' and (last=='feeder' or 'trucks' in field):
                link(asset,'item:'+value,field,'loadout machine')
            elif field[0]=='needs':
                link(asset,'asset:'+value,field,'required asset')

    def mesh(self,path,origin,file):
        with file.open('rb') as stream:
            magic,version,count,primitives,vertices,indices=struct.unpack('<4s5I',stream.read(24))
            if magic!=b'DIGM' or version not in (2,3,4):
                raise ValueError(f'unsupported mesh header {magic!r} version {version}')
            if 24+64*count+20*primitives+28*vertices+4*indices>file.stat().st_size:
                raise ValueError('truncated DIGM tables')
            for i in range(count):
                raw=stream.read(64)
                name=raw[:32].split(b'\0',1)[0].decode('utf8')
                node='model node:'+path+'#'+name
                self.declare(node,origin,str(file),['DIGM.nodes',i],byte_offset=24+64*i)
                self.link(node,'asset:'+path,origin,str(file),['DIGM.nodes',i],'model node table')

    def directory(self, root, origin, prefix=''):
        for file in sorted(root.rglob('*')):
            if not file.is_file() or file.is_symlink():
                continue
            path=prefix+file.relative_to(root).as_posix()
            if file.suffix.lower()=='.mesh':
                try:
                    self.mesh(path,origin,file)
                except (ValueError,OSError,struct.error) as exc:
                    self.warnings.append(f'{file}: {exc}')
            data=None
            if file.suffix.lower()=='.toml':
                try:
                    data=tomllib.loads(file.read_text(encoding='utf-8-sig'))
                except (OSError,ValueError) as exc:
                    self.warnings.append(f'{file}: {exc}')
            try:
                self.asset(path,origin,str(file),data)
            except (TypeError,AttributeError,KeyError,ValueError) as exc:
                self.warnings.append(f'{file}: unsupported declaration: {exc}')

    def station(self, file, origin):
        """Local adapters can contribute additional source declarations."""

    def mod(self, root):
        root=root.resolve()
        origin=str(root)
        if origin in self.providers:
            return
        self.providers[origin]={'root':origin,'load_order':'unknown',
                                'native_modules':[str(p) for folder in [root,*(root/'mods').glob('*')]
                                                  for p in sorted(folder.glob('*.dll'))],
                                'native_behavior':'unknown without runtime validation'}
        if not root.is_dir():
            self.warnings.append(f'Missing mod folder: {root}')
            return
        packaged=list((root/'mods').glob('*/override'))+list((root/'vehicle').glob('*/mod.toml'))
        if packaged or (root/'mods').is_dir():
            for child in sorted((root/'mods').glob('*')):
                if (child/'override').is_dir():
                    self.directory(child/'override',origin)
                elif (child/'mod.toml').is_file():
                    self.directory(child,origin)
            for manifest in sorted((root/'vehicle').glob('*/mod.toml')):
                self.directory(manifest.parent,origin,'vehicles/'+manifest.parent.name+'/')
            self.station(root/'station/station.cpp',origin)
            self.station(root/'station.cpp',origin)
        elif (root/'override').is_dir():
            self.directory(root/'override',origin)
        elif (root/'mod.toml').is_file():
            try:
                manifest=tomllib.loads((root/'mod.toml').read_text(encoding='utf-8-sig'))
            except (ValueError,OSError):
                manifest={}
            if manifest.get('format') in (1,2):
                self.directory(root,origin,'vehicles/'+root.name+'/')
            else:
                self.asset('manifests/'+root.name+'/mod.toml',origin,str(root/'mod.toml'),manifest)
                for child in sorted(root.iterdir()):
                    if child.is_dir() and child.name.lower() not in ('studio','tests','build','reference') and not child.name.startswith('.'):
                        prefix=('packages/'+root.name+'/' if 'mod' in manifest else '')
                        self.directory(child,origin,prefix+child.name+'/')
        else:
            self.directory(root,origin)

    def result(self):
        collisions={}
        duplicate_ids={}
        for key,defs in self.nodes.items():
            mods=[d for d in defs if d['provider']!='game']
            if key.startswith('asset:') and len(mods)>1:
                collisions[key]=mods
            if not key.startswith(('asset:','body:')) and len(defs)>1:
                # A replacement of the same game file shadows its declarations.
                if len(mods)>1 or len({e['file'] for e in defs})<len(defs) or (
                    mods and any(key.startswith('item:') and str(e['file']).endswith('mod.toml') for e in mods)):
                    duplicate_ids[key]=defs
        for origin,meta in self.providers.items():
            files=[k[6:] for k,defs in self.nodes.items() if k.startswith('asset:') and any(d['provider']==origin for d in defs)]
            meta.update(additions=sorted(set(files)-self.game_paths),overrides=sorted(set(files)&self.game_paths))
        return dict(nodes=dict(self.nodes),edges=self.edges,mods=self.providers,conflicts=collisions,
                    duplicate_ids=duplicate_ids,missing=[e for e in self.edges if e['target'] not in self.nodes],
                    warnings=self.warnings,load_order='unknown; input enumeration does not establish loader order')


def search(index, query):
    q=query.casefold()
    keys=[k for k,defs in index['nodes'].items() if q in k.casefold() or any(
        q in str(d.get('name') or '').casefold() or q in d['file'].casefold() for d in defs)]
    uses=defaultdict(list)
    used=defaultdict(list)
    for edge in index['edges']:
        uses[edge['source']].append(edge)
        used[edge['target']].append(edge)
    return [dict(id=k,definitions=index['nodes'][k],uses=uses[k],used_by=used[k]) for k in keys]


"""Assemble a shared H01-only runtime from verified official resources.

Run the Benchmark's assemble_scene_bundle.py for xr1-h01-741-v1 first.
No downloads, credentials, scene edits or controller training are performed.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(8<<20),b''):h.update(chunk)
    return h.hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('benchmark-source','h01-assets','groot-weights','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    repo=args.benchmark_source.resolve();assets=args.h01_assets.resolve();out=args.output.resolve()
    lock=json.loads((Path(__file__).resolve().parents[1]/'src/roboexperience_dojo/compatibility.lock.json').read_text())
    commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=repo,text=True).strip()
    if commit!=lock['benchmark_commit']:raise ValueError('Use the pinned Benchmark Git commit')
    if out.exists():raise ValueError('Use a new output directory')
    rows=json.loads((repo/'resources/scene-bundles/full40-render-control.json').read_text())['code_files']
    h01=json.loads((repo/'resources/scene-bundles/xr1-h01-741-v1.json').read_text())
    pending=[]
    for row in rows:
        if not row['path'].startswith('bundle/'):continue
        source=repo/row['source']
        if digest(source)!=row['sha256']:raise ValueError('Code hash mismatch: '+row['source'])
        pending.append((source,out/row['path'],'copy'))
    prefix='runtime/xr1-741/active/'
    for row in h01['asset_files']:
        if not row['path'].startswith(prefix):continue
        source=assets/row['path']
        if digest(source)!=row['sha256']:raise ValueError('Asset hash mismatch: '+row['path'])
        pending.append((source,out/'bundle'/row['path'][len(prefix):],'link'))
    for row in lock['controller_weights']:
        source=args.groot_weights.resolve()/Path(row['path']).name
        if digest(source)!=row['sha256']:raise ValueError('Controller hash mismatch')
        pending.append((source,out/'bundle'/row['path'],'link'))
    for source,target,mode in pending:
        target.parent.mkdir(parents=True,exist_ok=True)
        if mode=='copy':shutil.copyfile(source,target)
        else:target.symlink_to(source)
    manifest=repo/'portable/xr1_h01/config-template/runtime/xr1-741/deployment/assets-manifest.json'
    task=json.loads(manifest.read_text())['tasks']['H01']
    target=out/'bundle/assets/full40/H01/task.json'
    target.write_text(json.dumps(task,ensure_ascii=False,indent=2)+'\n')
    receipt=dict(benchmark_commit=commit,scope='H01 only; frozen initial slot 01',
        task_source=str(manifest.relative_to(repo)),task_source_sha256=digest(manifest),
        task_sha256=digest(target),files=len(pending),assets_root=str(assets),
        asset_storage='read-only shared symlinks; keep the source asset directory')
    (out/'INSTALL.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps(receipt,indent=2))


if __name__=='__main__':main()

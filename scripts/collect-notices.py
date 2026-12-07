"""Preserve installed dependency license files beside a frozen distribution."""
import argparse
from importlib import metadata
from pathlib import Path
import shutil
import sys

parser = argparse.ArgumentParser()
parser.add_argument('destination', type=Path)
args = parser.parse_args()
root = args.destination/'THIRD_PARTY_NOTICES'
root.mkdir(parents=True, exist_ok=True)
inventory = []
for dist in metadata.distributions():
    name = dist.metadata.get('Name', 'unknown')
    inventory.append(f'{name} {dist.version}')
    for item in dist.files or []:
        path = Path(str(item))
        if not any(part.lower().startswith(('license', 'licence', 'copying', 'notice', 'copyright')) for part in path.parts):
            continue
        if path.is_absolute() or '..' in path.parts:
            continue
        source = Path(dist.locate_file(item))
        if source.is_file():
            target = root/name/path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
python_license = Path(sys.base_prefix)/'LICENSE.txt'
if python_license.is_file():
    shutil.copy2(python_license, root/'Python-LICENSE.txt')
(root/'inventory.txt').write_text(
    'Build environment packages; not every package is included in the executables.\n'
    + '\n'.join(sorted(set(inventory))) + '\n', encoding='utf-8')
print(f'Collected {len(list(root.rglob("*")))} notice files/directories')

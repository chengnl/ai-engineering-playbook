#!/usr/bin/env python3
"""Check selected direct compiled-class dependency boundaries using JDK jdeps."""
import argparse
from pathlib import Path
import re
import subprocess
import sys


def violations(source, target):
    jdbc = target.startswith(('java.sql.', 'javax.sql.', 'org.springframework.jdbc.'))
    if '.controller.' in source and ('.repository.' in target or jdbc):
        return True
    if '.service.' in source and jdbc:
        return True
    if '.repository.' in source and ('.service.' in target or target.endswith('.ModelGateway')):
        return True
    if '.policy.' in source and (jdbc or '.repository.' in target or target.endswith('.ModelGateway')):
        return True
    return False


HORIZONTAL_PACKAGES = frozenset({
    'controller', 'service', 'repository', 'policy', 'model', 'dto', 'adapter', 'job', 'config', 'api', 'contract',
})
PUBLIC_PACKAGES = frozenset({'api', 'contract'})


def module_violations(classes, base_package, modules, edges):
    package_path = classes.joinpath(*base_package.split('.'))
    violations = set()
    present = set()
    for compiled in package_path.rglob('*.class'):
        parts = compiled.relative_to(package_path).parts
        if len(parts) == 1 and parts[0].split('$', 1)[0].removesuffix('.class').endswith('Application'):
            continue
        if len(parts) < 3 or parts[0] not in modules:
            violations.add(f'{compiled.relative_to(classes)}: expected a declared domain module and an internal package')
        else:
            present.add(parts[0])
    for module in modules - present:
        violations.add(f'{base_package}.{module}: declared module contains no compiled classes in a layer package')
    prefix = base_package + '.'
    for source, target in edges:
        if not target.startswith(prefix):
            continue
        source_parts = source[len(prefix):].split('.')
        target_parts = target[len(prefix):].split('.')
        if (len(source_parts) >= 3 and len(target_parts) >= 2 and source_parts[0] in modules
                and target_parts[0] in modules and source_parts[0] != target_parts[0]
                and target_parts[1] not in PUBLIC_PACKAGES):
            violations.add(f'{source} -> {target}: cross-module dependencies must target api or contract')
    return violations


def check(classes, base_package, executable='jdeps', modules=()):
    classes = Path(classes)
    if not classes.is_dir() or not any(classes.rglob('*.class')):
        raise ValueError('compiled classes are missing; run a clean build first')
    if not re.fullmatch(r'[A-Za-z_]\w*(\.[A-Za-z_]\w*)+', base_package):
        raise ValueError('explicit base package required')
    modules = frozenset(modules)
    if any(not re.fullmatch(r'[a-z][a-z0-9_]*', module) or module in HORIZONTAL_PACKAGES for module in modules):
        raise ValueError('module names must be project-defined domain packages')
    result = subprocess.run([executable, '--ignore-missing-deps', '-verbose:class', '-filter:none', str(classes)], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise ValueError('jdeps failed; check JDK and class-file compatibility')
    edges = []
    for line in result.stdout.splitlines():
        match = re.match(r'\s+([\w.$]+)\s+->\s+([\w.$]+)', line)
        if match and match[1].startswith(base_package + '.'):
            edges.append(match.groups())
    if not edges:
        raise ValueError('no class dependencies in configured base package; do not report empty success')
    failures = {f'{a} -> {b}' for a, b in edges if violations(a, b)}
    if modules:
        failures.update(module_violations(classes, base_package, modules, edges))
    return sorted(failures)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--classes', required=True)
    parser.add_argument('--base-package', required=True)
    parser.add_argument('--jdeps', default='jdeps')
    parser.add_argument('--module', action='append', default=[], help='declared module package; repeat to enable domain checks')
    args = parser.parse_args()
    try:
        failures = check(args.classes, args.base_package, args.jdeps, args.module)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(str(error), file=sys.stderr)
        return 2
    if failures:
        print('\n'.join(failures), file=sys.stderr)
        return 1
    scope = 'including declared domain modules' if args.module else 'layer mode'
    print(f'PASS: selected direct compiled-class boundaries ({scope}); reflection, cycles and SQL require separate checks')
    return 0


if __name__ == '__main__':
    sys.exit(main())

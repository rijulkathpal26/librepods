import hashlib, json, os, re, subprocess

ANSI = re.compile(r'\x1b\[[0-9;]*[A-Za-z]')
STAMP = re.compile(r'^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ?')
# Tried in order: specific test failures first, generic errors last.
RULES = [
    ('test', r'^FAILED (\S+::.+?)(?: - .*)?$'),          # pytest
    ('test', r'^\s*● (?!Console)(.+)$'),                  # Jest
    ('test', r'^\s*--- FAIL: (\S+)'),                     # Go
    ('test', r'^(\S.* > .+) FAILED$'),                    # Gradle / JUnit
    ('error', r'^e: |error(\[\w+\]| TS\d+)?:|^npm (ERR!|error)|^Traceback'),
    ('error', r'^\* What went wrong:'),                   # Gradle
    ('error', r'##\[error\](?!Process completed)'),
]

def clean(log):
    return [STAMP.sub('', ANSI.sub('', l)) for l in log.splitlines()]

def analyse(log):
    lines = clean(log)
    for kind, rx in RULES:
        hits = [(i, m) for i, l in enumerate(lines) if (m := re.search(rx, l))]
        if hits:
            i = hits[0][0]
            tests = list(dict.fromkeys(m.group(1).strip() for _, m in hits))[:5] if kind == 'test' else []
            return tests, lines[max(0, i - 2):i + 12], True
    return [], lines[-20:], False

def key(job, test):
    return '<!-- cifail:%s -->' % hashlib.sha1(f'{job}|{test}'.encode()).hexdigest()[:12]

def render(job, url, log, history, pr):
    tests, snippet, found = analyse(log)
    out = [f'### CI failed: `{job}`', '' if found else '_No known error pattern. Showing the end of the log._']
    marks = []
    for t in tests:
        k = key(job, t)
        marks.append(k)
        seen = sorted({n for n, body in history if k in body and n != pr})
        note = f' (also failed on {", ".join(f"#{n}" for n in seen)}, possibly flaky)' if seen else ''
        out.append(f'- `{t.replace("`", "")}`{note}')
    text = '\n'.join(l[:300] for l in snippet).replace('~~~', '~ ~ ~')
    out += ['', '~~~text', text, '~~~', f'[Full log]({url})'] + marks
    return '\n'.join(out)

def gh(*args):
    return subprocess.run(['gh', 'api', *args], capture_output=True, text=True, errors='replace', check=True).stdout

def main():
    repo, run, attempt, sha = (os.environ[k] for k in ('REPO', 'RUN_ID', 'ATTEMPT', 'SHA'))
    base = f'repos/{repo}'
    pulls = json.loads(gh(f'{base}/pulls?state=open&per_page=100'))
    pr = next((p['number'] for p in pulls if p['head']['sha'] == sha), None)
    if pr is None:
        return print('No open PR for this commit.')
    old = json.loads(gh(f'{base}/issues/comments?sort=created&direction=desc&per_page=100'))
    history = [(int(c['issue_url'].rsplit('/', 1)[1]), c['body'] or '') for c in old if c['user']['type'] == 'Bot']
    jobs = json.loads(gh(f'{base}/actions/runs/{run}/attempts/{attempt}/jobs?per_page=100'))['jobs']
    for j in [j for j in jobs if j['conclusion'] == 'failure'][:3]:
        body = render(j['name'], j['html_url'], gh(f'{base}/actions/jobs/{j["id"]}/logs'), history, pr)
        gh(f'{base}/issues/{pr}/comments', '-f', f'body={body}')

if __name__ == '__main__':
    main()

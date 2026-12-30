"""수집 처리 중에만 원본을 메모리에서 사용한다."""
import subprocess


def get(url, span=None):
    args = ['curl', '--disable', '--proto', '=https', '-fsSL', '--retry', '2', '--retry-delay', '2', '--connect-timeout', '10',
            '--max-time', '100', '--max-filesize', '12000000']
    if span:
        args += ['--range', f'{span[0]}-{span[1]}', '--max-filesize', '900000']
    raw = subprocess.check_output([*args, url])
    if not raw or (span and len(raw) != span[1] - span[0] + 1):
        raise ValueError(f'응답 길이 오류 {url}')
    return raw

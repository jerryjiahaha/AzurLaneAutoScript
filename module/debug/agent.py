"""Error-case agent: analyze a confirmed error case, write the report, attempt
rule-based auto-fix, and optionally enrich the diagnosis with an LLM.

Invoked from Alas.save_error_log() after the case directory is finalized. All
entry points are exception-safe: the caller is inside error handling and the
agent must never make the situation worse.
"""

import json
import os

from module.debug import settings
from module.debug.analyzer import analyze, write_report
from module.debug.rules import apply, decide
from module.logger import logger


def _llm_analyze(findings):
    """Optional OpenAI-compatible enrichment. Returns a text summary or None."""
    if not settings.LLM_API_KEY:
        return None
    import urllib.request

    digest = {
        'error': findings['error'],
        'frames': findings['frames'],
        'page_checks': [
            {'name': item['name'], 'sim': item['sim'], 'flag': item['flag']}
            for item in findings.get('page_checks', [])
        ],
        'confirm_popup': findings.get('confirm_popup', {}),
        'screen_text': findings.get('screen_text', []),
    }
    payload = {
        'model': settings.LLM_MODEL,
        'messages': [
            {'role': 'system',
             'content': 'You are a debugging agent for Azur Lane Auto Script (ALAS), '
                        'an automation tool. Given an error-case digest, state the most '
                        'likely root cause in 3-5 sentences and the recommended fix.'},
            {'role': 'user', 'content': json.dumps(digest, ensure_ascii=False)},
        ],
        'temperature': 0.2,
        'max_tokens': 500,
    }
    req = urllib.request.Request(
        f'{settings.LLM_BASE_URL}/chat/completions',
        data=json.dumps(payload).encode('utf-8'),
        headers={
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {settings.LLM_API_KEY}',
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode('utf-8'))
    return data['choices'][0]['message']['content']


def run_agent(case_dir, device=None, config=None, moved_frames=0):
    """Analyze a finalized error case directory and attempt auto-fix.

    Args:
        case_dir (str): Formal case directory under log/error/.
        device: Optional Device instance (for the live-click rule).
        config: Optional config object (recorded in the report).
        moved_frames (int): Frames the error tracker staged before the freeze.

    Returns:
        dict: findings with fix_actions populated, or None on failure.
    """
    try:
        findings = analyze(case_dir, config=config, progressive=moved_frames)
        frames = []
        for name in sorted(os.listdir(case_dir)):
            if name.endswith('.png'):
                import cv2
                image = cv2.imread(os.path.join(case_dir, name))
                if image is not None:
                    frames.append((name, cv2.cvtColor(image, cv2.COLOR_BGR2RGB)))

        actions = decide(findings, frames)
        if actions:
            findings['fix_actions'] = apply(actions, case_dir, frames, device=device)
        else:
            findings['fix_actions'] = []

        llm_summary = _llm_analyze(findings)
        if llm_summary:
            md = os.path.join(case_dir, 'analysis.md')
            with open(md, 'a', encoding='utf-8') as f:
                f.write('\n## LLM analysis\n\n' + llm_summary.strip() + '\n')
            logger.info('[Debug] LLM analysis appended to case report')

        write_report(case_dir, findings)  # refresh with fix_actions
        logger.info(f'[Debug] Agent finished for {case_dir}')
        return findings
    except Exception as e:
        logger.warning(f'[Debug] Agent failed for {case_dir}: {e}')
        return None

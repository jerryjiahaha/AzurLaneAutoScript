# Commit the resolution + themed-OCR work in small local stages.
# Run from the repository root:
#     powershell -NoProfile -ExecutionPolicy Bypass -File dev_tools/commit_stages.ps1
$ErrorActionPreference = 'Stop'

function Invoke-Stage {
    param(
        [Parameter(Mandatory = $true)][string[]]$Files,
        [Parameter(Mandatory = $true)][string]$Message
    )

    git add -- $Files
    if ($LASTEXITCODE -ne 0) {
        throw "git add failed before commit: $Message"
    }
    git commit -m $Message
    if ($LASTEXITCODE -ne 0) {
        throw "git commit failed: $Message"
    }
}

Invoke-Stage -Files @(
    'dev_tools/TODO_resolution_themed_ocr.md'
) -Message 'docs(dev): add resolution and themed-OCR remediation plan'

Invoke-Stage -Files @(
    'module/ocr/themed.py'
) -Message 'refactor(ocr): extract shared themed OCR helpers'

Invoke-Stage -Files @(
    'module/handler/info_handler.py',
    'module/combat/combat.py'
) -Message 'fix(ocr): make themed popup and quit OCR robust to resolution and channel order'

Invoke-Stage -Files @(
    'module/device/screenshot.py',
    'module/device/device.py'
) -Message 'feat(device): keep native screenshot and harden ultrawide letterbox fallback'

Invoke-Stage -Files @(
    'module/device/control.py'
) -Message 'fix(device): map hierarchy native coordinates for minitouch and MaaTouch'

Invoke-Stage -Files @(
    'dev_tools/regression_resolution.py'
) -Message 'test(device): add multi-resolution regression harness for themed OCR'

Invoke-Stage -Files @(
    'dev_tools/TODO_resolution_themed_ocr.md',
    'dev_tools/COMMIT_PLAN.md',
    'dev_tools/commit_stages.ps1'
) -Message 'docs(dev): update resolution remediation TODO and commit plan'

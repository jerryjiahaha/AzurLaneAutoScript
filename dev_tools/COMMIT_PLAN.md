# Manual commit plan

Shell execution is unavailable in the current assistant environment, so these
are the intended local commits for the current branch:

```bash
# stage 1
git add dev_tools/TODO_resolution_themed_ocr.md
git commit -m "docs(dev): add resolution and themed-OCR remediation plan"

# stage 2
git add module/ocr/themed.py
git commit -m "refactor(ocr): extract shared themed OCR helpers"

# stage 3
git add module/handler/info_handler.py module/combat/combat.py
git commit -m "fix(ocr): make themed popup and quit OCR robust to resolution and channel order"

# stage 4
git add module/device/screenshot.py module/device/device.py
git commit -m "feat(device): keep native screenshot and harden ultrawide letterbox fallback"

# stage 5
git add module/device/control.py
git commit -m "fix(device): map hierarchy native coordinates for minitouch and MaaTouch"

# stage 6
git add dev_tools/regression_resolution.py
git commit -m "test(device): add multi-resolution regression harness for themed OCR"

# stage 7
git add dev_tools/TODO_resolution_themed_ocr.md
git commit -m "docs(dev): update resolution remediation TODO status"
```

Run from the repository root. No personal names or machine-specific paths are
included in these messages.

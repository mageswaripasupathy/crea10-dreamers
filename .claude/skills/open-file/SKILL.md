---
name: open-file
description: Open a file in the user's VS Code editor using the code CLI. Accepts a file path (absolute or relative to the workshop root) and optionally a line number.
---

# Open File

Opens a file in the user's code-oss editor.

## Steps

1. Run from the workshop root:
   ```bash
   code -g <path>
   # or with a line number:
   code -g <path>:<line>
   ```
2. Tell the user the file is now open in their editor.

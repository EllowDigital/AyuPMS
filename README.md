<div align="center">

# AyuPMS

**Smarter Living. Better Patient Care.**

An offline personal and family management system for Windows.

![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square)
![PySide6](https://img.shields.io/badge/PySide6-41CD52?style=flat-square)
![SQLite](https://img.shields.io/badge/SQLite-003B57?style=flat-square)
![Platform](https://img.shields.io/badge/Platform-Windows-2563EB?style=flat-square)

</div>

---

## Overview

AyuPMS organizes personal and household information in a desktop workspace, with local storage rather than a required cloud service.

| Workspace | Purpose |
| :--- | :--- |
| My Family | Family profiles and personal information |
| Health Center | Health records, medicines, appointments and reminders |
| My Records | Medical documents, prescriptions, reports and personal files |
| Dashboard & settings | Household overview and application preferences |

## Quick start

Use Windows and a Python installation compatible with PySide6 6.8 or newer (below 7).

```powershell
git clone https://github.com/EllowDigital/AyuPMS.git
cd AyuPMS
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe AyuPMS.py
```

The current application source is on `main`. Develop documentation and future reviewed changes on `dev`, then open a pull request to `main`.

## Developer reference

| Path | Responsibility |
| :--- | :--- |
| `AyuPMS.py` | Desktop interface, storage and application logic |
| `assets/` | Bundled branding and interface resources |
| `requirements.txt` | PySide6 dependency range |
| `settings.json` | Repository configuration file |

## Data and privacy

The application uses a local SQLite database and document directories under `C:\Users\Public\EllowDigital\AyuPMS`. A shared Windows Public folder is not inherently private: review filesystem access, protect backups and exports, and use synthetic records for development. Never commit family profiles, medical records, documents, database files, credentials or logs.

AyuPMS is an organizational tool, not medical advice or a replacement for a healthcare professional.

## Support and licensing

Use [GitHub Issues](https://github.com/EllowDigital/AyuPMS/issues) for reproducible bugs without personal information. No repository-wide license file was identified on the inspected main branch; confirm reuse permissions with the maintainer.

---

<div align="center">
<sub>Developed by <a href="https://github.com/EllowDigital">EllowDigital</a></sub>
</div>

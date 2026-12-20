# AI Research & Document Intelligence Platform

Starter project for a document question-answering app.

See [LEARNING_NOTES.md](LEARNING_NOTES.md) for the module notes, interview Q&A, and planned scope.

## Stack

- Frontend: React + Vite
- Backend: FastAPI
- Database: SQLite
- Later modules: PDF and DOCX text extraction, chunking, retrieval, and LLM answers with citations

## Start Docwise on Windows

After both sets of dependencies are installed, run this from the repository root:

```powershell
.\start-docwise.ps1
```

The launcher waits for FastAPI to become healthy at `127.0.0.1:8000` and then starts Vite on port 5173. If Vite is already running, use `.\start-docwise.ps1 -BackendOnly` instead. The backend-only mode enables Python reload. With the combined launcher, restart it after changing Python code. If you use Gemini, set `GEMINI_API_KEY` in the PowerShell window that starts FastAPI.

If Vite logs `ECONNREFUSED 127.0.0.1:8000`, the frontend is running but its API proxy could not connect to FastAPI. Check the backend terminal for startup errors, or check `backend/data/dev-backend.error.log` when using the combined launcher.

## Run the frontend

In a frontend terminal:

```powershell
cd frontend
npm install
npm run dev
```

## Run the backend

Use Python 3.11 or newer. In a separate backend terminal, create and activate a virtual environment once:

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Then install backend packages and start the API:

```powershell
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

Run the pip install command again when requirements.txt changes. The backend uses Python packages, so use npm only inside frontend.

The API runs at http://127.0.0.1:8000. Its interactive API page is at http://127.0.0.1:8000/docs.

## PDF and DOCX upload module

Choose a text-based PDF or Word DOCX file from the frontend. The API accepts files up to 20 MiB, checks the extension and expected file signature, saves the file under backend/storage/uploads with a generated storage name, and stores its display name, size, and status in SQLite. New uploads are parsed immediately. SQLite stores each nonempty PDF page, Word body paragraph, or table row with its source. The upload screen previews the first section. Upload an older file again to extract its text into a new record.

The database is created at backend/data/app.db when the API starts. Uploaded files and local database files are excluded from Git.



## Answer with citations

Install Ollama for Windows, start its local service, and run `ollama pull qwen2.5:3b` in PowerShell. Select a document and choose **Answer with citations**. FastAPI contacts Ollama on 127.0.0.1:11434. To compare another installed local model, set OLLAMA_MODEL in the backend shell and restart Uvicorn. An API key is unnecessary.

### Optional Gemini answers

Create an API key in [Google AI Studio](https://aistudio.google.com/api-keys) for a project with free-tier access. Stop FastAPI with Ctrl+C. In PowerShell, run the following and paste the key at the masked prompt.

~~~powershell
Set-Location backend
$secret = Read-Host 'Gemini API key' -AsSecureString
$env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new('', $secret).Password
Remove-Variable secret
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
~~~

The key stays in that PowerShell session and its backend process. The request uses Gemini 3.5 Flash-Lite when you select it under **Answer model** and submit with **Answer with citations**. Google receives your question and retrieved excerpts. Qwen starts selected and runs locally. Check [Google's pricing](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite) and your project's tier before use.

### Hybrid search

Docwise combines SQLite BM25 with a local Ollama embedding model. Start Ollama and install the model with `ollama pull all-minilm`. If Ollama is unavailable, search uses BM25. From the backend folder, run `.\.venv\Scripts\python.exe -B evaluate_retrieval.py` to compare the two methods on the sample benchmark. The search endpoint also accepts `mode=bm25` for a keyword-only comparison.

### Local accounts

Open Docwise through Vite and choose **Sign up**. Use a username with 3 to 32 letters, digits, periods, underscores, or hyphens, plus a password of 8 to 128 characters using letters, numbers, and the symbols . @ _ * & ^ % $ # !. Include at least 3 letters, 1 number, and 1 of those symbols. Then use **Sign in**. **Sign out** ends the login while keeping your documents for next time. Uploads created before accounts were added remain on disk and have no account owner. Re-upload them from your account to use them privately.

The Vite development and preview servers proxy /api to FastAPI on port 8000. If you deploy the built frontend, serve /api on the same HTTPS origin as the frontend.

Password recovery is outside the current scope.

### My documents

Select an upload in **My documents** to search or ask about it. **Delete** asks for confirmation and removes the file and searchable text. If the original file is locked, it disappears from search immediately and FastAPI retries physical cleanup in the background.

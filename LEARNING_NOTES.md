# AI Research & Document Intelligence Platform — Learning Notes

This is our running study journal. After each module, add simple explanations, decisions, and interview questions with answers.

## Product scope

### First version: text documents

- The website means our React app, where a user uploads a document and asks questions about it.
- Initial formats: text-based PDFs and Word documents (`.docx`).
- The app extracts text, finds relevant passages, and returns an answer with source references.
- V1 does not include crawling arbitrary web pages, Excel workbooks, image reasoning, or handwritten text.
- Scanned PDFs are images rather than selectable text; handling them needs OCR and belongs in a later phase.

### Later extensions

- Excel: preserve workbook, sheet, row, column, and cell context. Use code for exact calculations; use the language model to explain results.
- Images and diagrams: a vision-capable model can interpret visual content, while OCR turns visible words into searchable text.
- Handwriting: use handwriting-aware OCR and show the original page so users can check uncertain readings.

## Shared data flow

Upload PDF or DOCX → validate the file → save it → extract text → split text into useful sections → search for sections related to a question → ask the language model to answer from those sections → show the answer with its sources.

Each format needs its own text extractor, but the later search and answer steps can be shared. Keep source details with each text section: a PDF page number, or a DOCX heading and table context. This is how the app can show where an answer came from.

## Module 1 — Project foundation

**Status:** Discussed.

- React builds the web interface.
- Vite runs the frontend during development and builds it for deployment.
- FastAPI receives requests and runs backend work.
- SQLite stores structured records such as documents, extracted sections, and chat messages.
- RAG means retrieve useful source passages, then give those passages to the language model as context for an answer.
- A citation lets the reader check the answer against the original document.

### Interview questions

**Q: What is RAG?**
A: RAG searches for useful passages in a knowledge source and gives them to a language model with the question. The model can answer using those passages, and the app can show where the answer came from.

**Q: Why not send an entire document to the model every time?**
A: Searching first gives the model a smaller set of relevant passages. This can reduce unnecessary input and makes it easier to attach sources to the answer.

**Q: What does each main technology do?**
A: React displays the app, FastAPI provides its API, SQLite stores records, and the RAG pipeline finds evidence for the language model.

## Module 2 — App skeleton

**Status:** Starter files created; both servers were reported running.

- `frontend/src/main.jsx` starts the React app in the page.
- `frontend/src/App.jsx` describes the interface.
- FastAPI routes are functions connected to URLs. For example, `/api/health` is a small route that reports the backend is running.
- CORS is a browser rule that controls which frontend addresses may call the backend. The frontend and backend run on different local ports.
- Python includes SQLite support, so basic database work does not need a separate database server.

### Interview questions

**Q: What is an API endpoint?**
A: It is a URL and an action on the backend. The frontend sends a request to that URL to ask the backend to do something or return information.

**Q: Why configure CORS?**
A: The browser treats different origins, including different ports, as separate. CORS tells it which frontend origins are allowed to call the API.

## Module 3 — PDF and DOCX upload

**Status:** PDF and DOCX upload code implemented; local end-to-end upload check is still pending.

- The frontend puts the selected file into `FormData` and sends it to FastAPI as `multipart/form-data`. The browser sets the content-type boundary, so frontend code should not set that header manually.
- FastAPI's `UploadFile` provides a file-like interface. The endpoint reads the file in chunks instead of copying the entire PDF into one application memory value.
- The browser's picker filter for `.pdf` and `.docx` is only a convenience. The backend checks the extension and expected opening bytes.
- The signature check catches obvious mismatches. A ZIP signature alone does not prove the DOCX package is valid, and a PDF signature does not prove every page can be parsed. Full parsing belongs in the extraction module.
- The backend saves the bytes under a random storage name and keeps the original filename as display metadata. This avoids using user-supplied names as file paths.
- SQLite stores the original name, storage name, size, and upload status. It does not store the PDF bytes.
- The endpoint rejects files over 20 MiB and reads in 1 MiB chunks. A production deployment should also cap request size before multipart parsing.
- The backend saves a temporary file first, then renames it when the upload is complete. This avoids treating a partial upload as a finished file.
- The frontend shows success or an error from the API. The API uses clear HTTP errors for unsupported types, mismatching signatures, and excessive size.

### Interview questions

**Q: Why use `UploadFile` instead of receiving the whole file as `bytes`?**
A: A whole-file byte value can use a lot of memory. `UploadFile` gives us a file-like object that we can read a piece at a time.

**Q: Why validate a file on the backend if the browser only lets users choose PDFs?**
A: A browser filter can be bypassed. The server must check every uploaded file because it is the part that saves and processes the data.

**Q: Why save the file and its metadata separately?**
A: The file is binary content, while SQLite is useful for searchable records about that file. The record can point to the generated storage name.

**Q: Why not trust the uploaded filename?**
A: It is supplied by the user and could collide with another file or include path information. We use a generated name for storage and keep the supplied name only for display.

**Q: How does the upload route recognize a DOCX file?**
A: It checks the DOCX extension and the common ZIP file signature used by DOCX packages. The Word parser we add later will check that the package contents are actually valid DOCX.

**Q: What does the 20 MiB limit protect?**
A: It limits the file size this endpoint will save. For production, a request-body limit at the server or proxy is also needed so a very large request is stopped earlier.

## Multi-format design decisions

- PDF sources should retain page numbers.
- DOCX extraction should include paragraphs and tables, not just plain paragraphs. A useful source label can include a heading or table location.
- XLSX data should keep sheet and cell context, such as `Sales!B4`, together with row and column labels. A language model should not be trusted to do exact financial arithmetic by guessing; code can calculate and the model can explain.
- OCR and vision are different jobs. OCR recognizes characters in pixels. Vision analysis can interpret what a chart, diagram, or photo shows. A product may use both.
- For handwritten pages, recognition can be uncertain. Keep the source image available and let users verify important extracted text.
- Answers should say when the indexed evidence does not answer the question instead of inventing a citation.

## Roadmap

1. Finish and verify text-based PDF and DOCX upload.
2. Extract text from PDFs and preserve page references.
3. Extract DOCX paragraphs and tables with useful source labels.
4. Add chunking, search, RAG answers, and citations for both formats.
5. Build a small question-and-answer evaluation set and measure retrieval and answer grounding.
6. Add Excel as a structured-data feature.
7. Add image understanding and OCR for scanned pages and handwriting.

## References

- [FastAPI file uploads](https://fastapi.tiangolo.com/tutorial/request-files/)
- [PyMuPDF OCR](https://pymupdf.readthedocs.io/en/latest/ocr/index.html)
- [python-docx quickstart](https://python-docx.readthedocs.io/en/latest/user/quickstart.html)
- [openpyxl workbook reading](https://openpyxl.readthedocs.io/en/stable/tutorial.html)
- [Image and vision concepts (OpenAI API example)](https://developers.openai.com/api/docs/guides/images-vision?api-mode=responses)


## Module 4 — Extract text from PDF and DOCX

When you upload a file, the backend reads its text before marking it extracted. SQLite saves the document and its sections together. React shows up to 500 characters from the first section. Earlier uploads can be uploaded again to run extraction.

**Why keep a source label?** If a sentence comes from page 7, saving that number now lets us cite page 7 later. For Word we save a paragraph number or table row because page breaks can move when layout changes.

**What if a PDF contains scans?** The PDF reader uses the page's text layer. We skip pages without text and explain that OCR is needed if the whole document has no readable text. A mixed PDF may yield only some pages.

**How do we keep a Word table readable?** We keep the cells in each row together. For example, a row containing April and 120 becomes “April | 120” with a label such as “Table 1, row 2”. This module covers main-body paragraphs and top-level tables.

**How do we handle a broken file?** Parsing happens before we commit the upload. If reading fails, the temporary file is cleaned up. Saving all section rows in one SQLite transaction prevents a half-saved document.

## Module 5 — Splitting sections into chunks

A section is one extracted page, Word paragraph, or table row. We keep that full text in the existing chunks table. Each smaller search chunk lives in passages and links back to its section. This lets us cite the source and split it differently later. On startup the backend fills in passages for sections saved by earlier versions.

**How big is a chunk?** We start with up to 200 whitespace-separated words. A smaller passage can focus on one fact. A larger passage can keep a rule together with its explanation. Words are easy to inspect during development. Model token counts can differ, especially for code or languages without spaces.

**Why repeat 40 words?** A split can separate a rule from an exception. For a 350-word page, the two chunks cover words 1–200 and 161–350. Both contain words 161–200. This overlap costs storage and can produce repeated search results. Each new page, paragraph or row starts fresh for accurate citations.

**What about a short paragraph?** A 35-word paragraph produces one chunk. It might need a neighboring paragraph to answer a question; we can measure that when we implement retrieval.

**How would you choose these settings in an interview?** Start with a working baseline, then label example questions with the passage containing the answer. Compare smaller and larger chunks and several overlap sizes. Measure how often the top five results contain the evidence, how many results repeat it, and how much text goes to the model. Our 200/40 settings are a starting experiment.

## Module 6 — Retrieve evidence for a question

Select a document and enter a question. SQLite FTS5 searches saved passages using meaningful question words. It drops common English words and reduces related endings to a common stem. A passage matching at least one search term can qualify. BM25 orders matches, and the API returns up to five from the selected document with their section labels and chunk numbers.

**Why BM25?** Words that occur in fewer indexed passages tend to distinguish topics. Repeated matches help with diminishing returns, and BM25 adjusts for passage length. For a question about a refund deadline, a passage containing both terms often ranks ahead of one mentioning only refunds. Ranking uses statistics from the whole index, while results are filtered to the chosen document.

**Can the top result still be wrong?** Yes. A passage might mention refunds without stating the deadline. Ranking measures word-based relevance. Synonyms like reimbursement and refund can also be missed. Evaluate retrieval by checking whether known supporting passages appear among the first five for sample questions.

**Where does the LLM fit?** This module implements retrieval in RAG. Generation comes next: give the question and selected passages to the LLM so it can answer with citations. No API key is required for retrieval.

The backend builds a searchable index for existing passages at startup and indexes new ones during upload. The original passage and its database link supply the displayed text and citation.

## Module 7 — Answer from retrieved passages

BM25 retrieves up to five passages. FastAPI numbers the excerpts and asks the local LLM for answer sentences, each with a passage ID and a supporting quote. FastAPI checks the ID and exact quote before attaching the page or paragraph and chunk number from SQLite.

**How do we choose the LLM?** Start with a small instruction-following model that fits the machine. Our configurable starting point is qwen2.5:3b. Compare models using identical questions and passages. Score answer correctness, whether each quote supports its sentence, correct abstentions, RAM usage and response time.

**What if the passages mention refunds but omit the deadline?** With zero matches we skip generation. With partial evidence we ask the model to return an empty list when it cannot answer. The UI reports insufficient evidence. Retrieval may have missed the answer elsewhere in the document.

**Can citations still be misleading?** Yes. An exact quote confirms where the words came from. A model might still misunderstand them. Inspect the quote next to the sentence and evaluate citation accuracy with known answers. Service failures are shown separately.

## Planned session cleanup

Uploaded documents should be temporary. On logout, delete that session's original files, document records, extracted sections, passages, and search index entries. When the user closes the website, use a server-side expiry as a fallback because a browser can close without delivering a final request. Decide the expiry duration and how multiple tabs share a session when implementing sessions. Current uploads still persist.

### Debugging a missing answer

Check the retrieved passage first, then the model draft, then its citation. A PDF line break can become a space when quoted. We accept whitespace changes and display the actual stored excerpt. We keep individually verified claims and retry once when no claim survives. An unverifiable citation gets a different message from missing evidence.

### Search labels with attached numbers

SQLite indexes Project 1 as two words. A query for project1 now searches for the original word and the adjacent phrase project 1. The phrase keeps the number tied to the label. This is query normalization. It runs before the LLM and uses the existing index.

### Optional answer provider

Qwen is the local default. Choosing Gemini for an answer sends the question and retrieved excerpts to Google's Gemini API. FastAPI requests the same answer structure from both providers and checks the source IDs and quotes against the same evidence.

**Interview question. Why keep retrieval separate from the model?** We can reuse SQLite search and citation checks with either provider. Running the same questions against the same passages lets us compare answers without changing the evidence.

**Where does the key live?** PowerShell passes it to FastAPI as an environment variable. The backend sends it in the request header to Google. The React app only sends the question and the selected provider.

## Module 8 — Comparing Qwen and Gemini

The benchmark uses a fictional handbook with known answers and page numbers. Each provider gets the same seven questions through the same Docwise retrieval and citation code. Four questions have an answer. Two have related passages that omit the answer. One retrieves nothing. Gemini runs only if explicitly selected and receives only these fictional examples.

- Retrieval checks whether a passage with the expected fact and page appears in the search results.
- Answer accuracy checks whether a returned sentence contains an accepted wording. Review the printed sentences for contradictions, extra claims, and valid paraphrases the check missed.
- Citation accuracy checks whether the same correct sentence cites the expected page with a quote containing the expected evidence. Read the quote to verify it supports the full sentence.
- Abstention checks whether Docwise says evidence is missing. Report related passages separately from zero matches. Zero matches bypass the model.
- Median latency is the middle elapsed answer time, including its search and retries. Provider errors are counted separately. First requests can take longer while a local model loads.

**Interview question. How would you tell whether the model or the search caused a wrong answer?** Check whether the source containing the answer was retrieved. If it was missing, improve retrieval. If it was present and the answer was still wrong, examine the model output and the citation check.

**Interview question. Why include questions without answers?** They show whether the system can avoid guessing when a passage mentions the topic but lacks the fact. A model that answers everything can look good if every benchmark question has an answer.

From the backend PowerShell session with GEMINI_API_KEY set, run `.\.venv\Scripts\python.exe -B evaluate_answers.py --providers qwen gemini`. Run it in another terminal with the key set if FastAPI is occupying the first one. Omit `gemini` to measure Qwen locally. These seven examples are a smoke benchmark, so compare a larger set before deciding which provider is better.

**First live run.** Qwen answered all four answerable questions with the expected citations, abstained on both questions with distractor passages, and had zero errors. The no-match question skipped generation. Median end-to-end time across all seven cases was 0.83 seconds. Gemini results are pending because the benchmark process has no Gemini key.

## Module 9 — Embeddings and hybrid retrieval

SQLite BM25 ranks passages by matching question words. Ollama's local all-minilm model converts the question and chunks into vectors. Cosine similarity compares the directions of those vectors. A chunk can rank well even if the question and source share few words.

We use weighted reciprocal rank fusion. Each list contributes weight / (60 + rank), with rank 1 at the top. BM25 has weight 1.2 and embeddings have weight 1.0. A passage found by both receives both contributions. The app returns five unique chunks and keeps their original page or paragraph references. A cosine score below 0.30 is excluded from the semantic list. These starting values can be tuned on a larger benchmark.

Passage vectors are computed on first use and cached in memory for up to four sets of passages. The question vector is computed per search. If the local embedding service is unavailable, search falls back to BM25. Existing uploads can use hybrid search without re-uploading.

**Interview question. Why combine ranks?** A BM25 score and a cosine score use different scales. Rank fusion rewards a passage that comes near the top of either list, with a boost when both lists agree.

**Interview question. How do we measure the benefit?** Use the same corpus and questions with each ranking method. Compare how often the right page appears in the first five results. Evaluate paraphrases, exact identifiers, and unrelated questions separately. This benchmark measures retrieval before either answer model runs.


**Live benchmark.** BM25 found the correct page in the top five for 1/3 paraphrases and 3/3 exact questions. Hybrid found it for 3/3 paraphrases and 3/3 exact questions. Neither returned a passage for the unrelated question. Hybrid returned an extra candidate for two questions, so a better hit rate does not imply higher precision. This small benchmark is a baseline.

### Tuning search for the actual question

The Project 1 PDF exposed two different problems. A typo could prevent search from finding anything. In another case the right page ranked first and the answer model still named the broad subject instead of the technique. We fixed both without changing the fusion weights.

The app normalizes common search and retrieval typos. The keyword branch gives general words like "using" less weight when there are stronger topic terms, and hybrid search can match search and retrieval as related terms. The embedding branch still uses the full normalized question. An explicit label such as Project 1 moves matching chunks ahead of otherwise similar items. For questions that ask about a technique, a labelled line that mentions search or retrieval can give the answer model a more focused excerpt with the original citation.

**Interview question. Why check the retrieved chunks before tuning weights?** If the right chunk is already present, changing weights may do little. Look at the quote and answer side by side. A valid quote can still support a different claim than the model's answer. In this case the specific answer is hybrid retrieval using BM25 and vector search.

#### Give general words a smaller weight

Words such as using, tell, show and explain can break a near tie between chunks that match the topic. Their combined bonus is capped at 10% of the chunk's topic-only BM25 score. A chunk that only matches those general words cannot enter the keyword results when the question also contains a topic term. If the question contains only lower-weight search terms, BM25 uses them directly. Embeddings still compare the full normalized question.

In a tie between "Search needs an index" and "Search uses an index", adding "using" moved the second passage up. A passage repeating "using" without mentioning search stayed out of the keyword results. The live retrieval benchmark still found the right page for all eight answerable questions in hybrid mode.

#### Scope named sections before answering

Project 3 ranked first, but the model could still see the Project 1 answer. A rank boost made Project 3 easier to find without restricting which claims the model could cite. For a question naming one project, Docwise now uses numbered headings in the extracted document to restrict evidence to that project when such headings are available. It clips chunks that overlap a boundary and keeps their original source labels.

**Interview question. Why is scoping different from ranking?** Scoping decides which evidence is eligible. Ranking orders the eligible evidence. A similar passage about Project 1 is ineligible when the question asks about Project 3. For a project-specific search-method question, Docwise also requires evidence that explicitly mentions a search-related term. This simple guard can decline a valid answer if the source only implies the technique.

When Docwise cannot answer, it names the requested topic when it can identify it safely. The wording refers to the passages checked. The benchmark counts abstention using the response status, so changing the wording does not change the metric.

## Module 10 — Reranking within the requested project

Docwise filters to the requested project before building the hybrid candidate list. The reranker receives only the candidates already in that list. It compares each candidate with the question and gives a small boost when several important query terms appear within 24 words of each other. Hybrid rank remains the baseline and the answer model gets up to five candidates. This first version uses a local rule. The search API accepts rerank=false for comparison.

**Interview question. Why run scoping first?** Scoping decides which sources may be used. Reranking decides which eligible source should come first. Even a very strong match from another project cannot be promoted into the results.

**Verification.** For the uploaded PDF, Project 3 still searched only page 2 and reported that it could not find a search or retrieval method. Project 1 still returned hybrid retrieval with its page 1 citation. A focused example moved the passage about a refund deadline ahead of an unrelated training deadline. The small benchmark stayed at 8/8 top-five hits with or without reranking, so it does not yet establish a quality gain.

### Handbook questions need different evidence

An overview question can have almost no useful search keywords. Docwise now uses opening passages for simple overview requests and asks the answer model to focus on the document's purpose. The Visa handbook's introduction on page 1 gives its purpose and scope directly.

A code question may find the right page while the search chunk ends midway through the function. For a clear Python function match, Docwise looks up the complete function in the stored source section, checks that it parses as Python, and displays the original code and source page with indentation preserved. It falls back to the normal answer flow when there is no clear function match. Parsing checks syntax, not whether the algorithm is correct for every input.

**Interview question. Why retrieve differently for a summary and a code snippet?** A summary needs the source's main purpose and scope. A code request needs a complete block, which may span two retrieval chunks.

### Fix typos using the selected document

For a word with at least five letters that is absent from the selected document, Docwise looks for a word one edit away. An edit can add, remove or replace one letter, or swap two neighboring letters. If the question already has topic words found in the document, a correction must occur on a line with one of those words. Ambiguous candidates are left alone. IDs containing numbers are outside this rule. The corrected question goes through regular retrieval and code matching.

For the Visa handbook, "frequency counning" and "frequency counting" returned the same original Python function from page 3. The word "counting" came from the document, so no handbook-specific question or answer entry was needed. This conservative rule can still miss multi-letter mistakes or a typo whose intended word appears far from other query terms.

## Module 11 — Clickable citations and source viewer

Every answer citation and passage result carries a section ID from retrieval. When a user clicks it, React asks FastAPI for that section under the selected document ID. FastAPI checks that the section belongs to that file. Matching by ID matters when a sentence appears on more than one page.

For PDF files, FastAPI returns the original filename and page number. React opens the original PDF with a page fragment such as #page=2. The extracted text is also available below the viewer and highlights the quoted text when it appears in the source. Native PDF rendering and page navigation depend on the browser's PDF support.

For Word files, the viewer shows the cited paragraph or table row with up to one extracted section on either side. It highlights the quote when present. Word documents can reflow with font and margin changes, so paragraph and table locations are used for citations.

**Interview question. How do you know a citation points to the right place?** Keep the document ID and originating section ID through retrieval and generation. Verify their relationship on the server. Then compare the claim with the original words and nearby context in the viewer.

**Verification.** A fixture repeated the same words on two PDF pages and in multiple Word sections. The PDF citation returned page 2 and its original file bytes. The Word citation returned the correct table row with neighboring paragraphs. An unrelated document ID was rejected. The frontend compiled.

#### Highlight the quote inside the PDF

When you click a PDF citation, FastAPI checks that the quote belongs to the cited page. PyMuPDF finds the coordinates of the words and adds a yellow annotation to a copy held in memory. React opens that copy at the cited page. The original upload remains unchanged. If exact text coordinates are unavailable, the viewer opens the original and shows the extracted text separately.

**Interview question. Why find coordinates as well as text?** The extracted quote tells us which words to highlight. PDF coordinates tell the viewer where those words appear on the printed page.

Verified a rendered highlight on page 2 of the Project 3 PDF. The original file was unchanged, and a quote absent from the cited page was rejected.

## Module 12 — Username and password accounts

Sign-up creates a username and stores a salted scrypt password hash in SQLite. Sign-in hashes the entered password with the saved salt and compares the result. The backend sends a random login token in an HttpOnly browser cookie and stores a hash of that token with its expiry. Sign-out deletes the login token from SQLite and leaves the user's uploads available for the next sign-in.

FastAPI checks document ownership for search, answers, and both the original and highlighted citation PDFs. Existing ownerless uploads stay on disk and are hidden from account workspaces. A fresh upload while signed in belongs to that account.

**Interview question. What is the difference between authentication and authorization?** Authentication checks who signed in. Authorization checks whether that account owns the document it is trying to open. A sign-in form alone cannot enforce document privacy.

**Interview question. Why store a password hash and a salt?** A hash lets the app verify a password without storing the original password. A different random salt for each account means identical passwords produce different hashes.

New passwords use 8 to 128 characters from letters, digits, and the symbols . @ _ * & ^ % $ # !. They need at least three letters, one digit, and one of those symbols. FastAPI enforces this at sign-up. Sign-in still accepts previously registered passwords.

## Module 13 — My documents and manual deletion

My documents lists uploads owned by the signed-in account. Select a filename to ask questions about it. Delete opens a confirmation dialog. After deletion, the file disappears from the library and its old search and citation URLs stop working. Signing out still keeps your uploads.

FastAPI checks ownership and then deletes the document in a SQLite transaction. Foreign keys remove the extracted sections and their smaller passages. A deletion trigger also clears each passage from the full-text search index. Docwise clears its in-memory passage embedding cache. The app does not reuse an old document ID for the next upload, so a saved link cannot point to a newly uploaded file.

The filesystem and SQLite do not share a transaction. Before committing the database changes, Docwise records the original filename in a cleanup queue. It removes the file immediately when possible. If the file is locked, the document becomes unsearchable immediately and the backend retries the file cleanup once a minute and on startup.

**Interview question. Why remove the index entry too?** Search uses a separate copy of the extracted text. Removing only the original file would leave searchable data behind. The database trigger cleans the index in the same transaction as the underlying passages.

## Module 14 plan — Evaluate across document topics

Docwise should answer from uploaded text regardless of the document's topic. Include movie guides, educational material, reports, and handbook examples across both PDF and Word. Use the same retrieval and answer flow for all of them. The example questions in the benchmark measure that flow.

For each topic, include questions about specific facts, summaries, paraphrases, misspellings, and details the file does not mention. Score answer correctness, whether the cited quote supports the claim, and whether the app correctly declines unsupported questions. Track typical and slow response times so improvements in accuracy can be weighed against latency. Compare Qwen and Gemini on the same public or fictional fixtures. Gemini remains opt-in.

The current format scope is PDFs and DOCX with extractable text. Scanned pages and questions that depend on images remain separate work.

### Module 14 — First cross-topic run

The benchmark uploads four fictional documents through the normal API. Movies and education each have one PDF and one DOCX. Both providers get the same twelve questions and use the same Docwise retrieval pipeline. A temporary account keeps this separate from user documents and its test uploads are removed afterward.

Eight questions have an expected answer; four ask for a detail intentionally left out. The script checks accepted wording, a matching source label, and a quote containing the expected evidence. That catches many failures, but manually read each quote and answer as well. A real quote can still fail to support the claim.

Qwen's live run answered 7/8 correctly with the expected citations: 3/4 for movies and 4/4 for education. It declined 2/4 unsupported questions. It made up a 10-dollar ticket price and a 100-student capacity while quoting passages that never stated those numbers. The misspelled Paper Comet discussion question produced an unverifiable citation and no answer. Median Qwen latency was 1.15 seconds, the slowest case took 5.70 seconds, and no request returned an API error. Results are a small baseline, not a general quality guarantee.

Gemini was unscored in this run. The live backend returned 503 because it could not see GEMINI_API_KEY. Run the comparison from the backend folder after starting FastAPI from a PowerShell session with the key set:

~~~powershell
.\.venv\Scripts\python.exe -B evaluate_topics.py --providers qwen gemini
~~~

**Interview question. Why score abstention separately from citation correctness?** Quoting a real passage does not prove the passage supports a claim. An answer that makes up a ticket price is a failure even if the quoted film description exists.

### Why Vite reported ECONNREFUSED

Vite forwards API requests to FastAPI on port 8000. If the FastAPI process is down, there is no listener to accept the connection, even though Vite itself is running. The Windows launcher checks FastAPI's health before starting Vite. Use its BackendOnly switch if the frontend is already open.

### Module 14 — Real PDFs from MMLongBench-Doc

I ran ten official Data Studio questions through Docwise's signed-in upload, answer, and citation API with local Qwen. The temporary database used copies of the Apple catalog, NTU prospectus, and 4K display manual. Reference row IDs were 1004, 1005, 1007, 99, 101, 102, 104, 307, 308, and 311. Seven rows have reference answers and three are marked unanswerable. References are from [the question table](https://huggingface.co/datasets/yubo2333/MMLongBench-Doc/viewer/default/train) and [the published PDFs](https://huggingface.co/datasets/yubo2333/MMLongBench-Doc/tree/main/documents).

The initial run had no fully correct answers with supporting citations. In one case it returned the expected count but cited unrelated ordering instructions. Other failures included choosing a deadline from an incomplete view of a table, inventing a safety bullet, and guessing which student was in a photo from nearby text.

**What changed.** For structured requests Docwise can recognize, it reads complete source sections. It compares dated application rows and keeps ties, uses the frequency rows to compare signal values, and counts bullets inside the named section. It keeps the original PDF page and source words in the citation. It now rejects some unsupported numeric and exclusivity claims and reports when a question requires visual evidence it cannot verify.

**What the retest showed.** The two applicant groups tied for the latest deadline on page 25. The second safety bullet was returned from page 25, and the app correctly reported that the list had seven bullets. The lowest-frequency signal was 3840 x 2160 at 30 Hz on physical PDF page 29. Other answerable cases still need stronger layout, image, or multi-page reasoning. Declining to guess on such a case is safer but does not count as a correct benchmark answer.

**Interview question. Why test answer accuracy and citation accuracy separately?** A model can guess the right number and quote an unrelated page. For a document assistant, the answer is only useful if a reader can check the fact in the cited source.

### Module 14 — Expanded real-PDF benchmark

I tested 12 fresh official questions across four documents with local Qwen and the signed-in FastAPI upload, answer, and source endpoints. The sample covered a Pew research report, two tutorial slide decks, and the RAPTOR paper. Three PDFs were already local and the paper came from the official benchmark. Data Studio row IDs were 0, 1, 3, 13, 14, 16, 19, 27, 29, 73, 74, and 75. The samples and reference pages are in [the question table](https://huggingface.co/datasets/yubo2333/MMLongBench-Doc/viewer/default/train) and [the PDF collection](https://huggingface.co/datasets/yubo2333/MMLongBench-Doc/tree/main/documents).

**Results.** The first pass answered 2 of 11 answerable questions with supporting citations. After changes and focused retests, 3 of 11 had grounded answers. Docwise also stopped inventing an answer for the one unanswerable figure question. The title of the mapping workshop module counted because the exact title was present on the cited physical PDF page 11, a different location from the benchmark's reference page. The eight existing retrieval checks still found their expected pages.

**What changed.** For an explicit definition question, Docwise first looks for a definition directly after the named heading in retrieved text. This gave the full law of good Gestalt on page 11. A table-of-contents citation cannot support a bibliography count. A direct population comparison must cite evidence for both groups and two numbers. A sum needs numeric evidence and a numbered pseudocode request needs code evidence. Visual questions that explicitly ask about charts or visual features now get a clearer response.

**What still failed.** The benchmark expected 1,051 cellphone interviews versus 795 foreign-born respondents, but the app could not produce a verified comparison. The bibliography total, screenshot table calculation, and RAPTOR questions combining facts or connecting a prose step to an appendix line still failed. I opened rendered slides to confirm that the 21% value and the two diagram shapes are visible but absent from the extracted text. These declines count as misses on answerable questions.

**Interview question. Why can a correct page still lead to a wrong answer?** A page can contain several numbers or describe several related ideas. The quote has to support each part of the answer. A heading can show where a bibliography begins, but it cannot tell us how many references meet a condition.

**Embedding check on the expanded sample.** BM25, hybrid search, and hybrid with reranking each returned at least one listed evidence page in the top five for 9 of 10 questions with page labels. In the RAPTOR pseudocode case, hybrid moved page 4 to the top but still missed page 18, which contains the appendix code. Reranking did not change the top-five results in this sample. A page hit measures where search looked, so it can still miss the relevant passage or one part of a multi-page answer. Before adjusting the embedding weights, compare whether each required piece of evidence is retrieved.

### Module 15 - Multi-part retrieval and citation checking

One question can need two different passages. Docwise now makes separate searches for supported multi-part question forms and keeps a citation for each part. When the second part refers to the first answer with a word like "it," the verified first answer helps narrow the next search. It returns a partial answer if it can verify only some parts. Explicit project questions keep the existing project scope.

For a survey comparison, Docwise looks for a count attached to each named group, then compares the two integers in Python. For an explicit model and challenge question, it looks for the source's stated relationship and checks that the challenge refers to the model found in the first part. For numbered pseudocode, it searches the main text for the step and the appendix for the matching algorithm. The viewer can highlight a verified multiline excerpt when the full text fails to match as a single string. The fallback requires one exact sequence of complete rendered lines after allowing for whitespace differences.

**Retest.** All three selected [MMLongBench-Doc](https://huggingface.co/datasets/yubo2333/MMLongBench-Doc/viewer/default/train) checks passed with supporting quotes. The survey report gave 1,051 cellphone interviews and 795 foreign-born respondents, both on physical PDF page 19. RAPTOR named Gaussian Mixture Models on page 3 and identified high-dimensional vector embeddings as the challenge on page 4. The pseudocode answer cited the step on page 5 and displayed the loop with the expected sorting line on page 18. The appendix prints the loop without step numbers, so the two citations show the connection. All six PDF previews contained highlights on the expected pages.

I also verified that a made-up answer phrase was dropped while a verified part was kept, and that an explicit Project 3 question stayed on the original scoped path. Hybrid search continued to find the expected page in all eight existing retrieval checks. The three-question retest used FastAPI with local Qwen configured and did not use Gemini.

**Interview question. Why check evidence coverage as well as top-five retrieval?** Finding one relevant page can count as a retrieval hit even when the question needs facts from two pages. Check that each required fact has a supporting quote, then combine those facts or use code to compare them.

#### Full benchmark retest after Module 15

Reran all 22 previously selected MMLongBench-Doc questions across seven public PDFs with local Qwen configured. In the earlier rounds, 6 of the 18 answerable questions had supported answers. The combined retest gave 9 of 18 supported answers and abstained on all 4 unanswerable questions. The three recovered answers were the Pew survey comparison, the RAPTOR model and challenge, and the RAPTOR pseudocode. All 22 answer requests completed and all 13 returned citations produced a PDF highlight on the cited page.

The nine remaining misses were the Apple iPad solution count and exclusive-use claim, the NTU badminton photo and school count, the Pew chart and bibliography count, both visual Gestalt questions, and the workshop file-size sum. Count citations by what their quotes support. A source preview can highlight the right words even if those words would be insufficient to answer a different question.

### Module 16 - Source-backed arithmetic

Docwise can add, subtract, multiply and divide two named quantities from an uploaded document. It can also use speed, distance and time relationships, or calculate average velocity from displacement and elapsed time. Search finds the measurements and their sources. Python Decimal performs the calculation and Docwise shows the equation and citations. This lets users check the inputs even when they come from different pages.

Docwise converts compatible units before adding or subtracting. For example, 1 km plus 500 m is 1.5 km. It reports incompatible units, a zero divisor, or a missing measurement instead of filling in values. Velocity includes direction. If you provide only distance traveled and elapsed time, Docwise can calculate average speed. With 90 km of displacement east over 1.5 hours, it can calculate 60 km/h east. It can cite direction separately if the document labels it as the direction of displacement.

**Verification.** All 17 temporary PDF questions behaved as expected through the signed-in FastAPI endpoints. They covered all four arithmetic operations, numbers on separate pages, converting units, calculating motion quantities, and cases with missing direction, incompatible units and division by zero. The survey and two RAPTOR answers still passed, and all eight existing retrieval checks still found their expected pages. The benchmark file-size sum still lacks verified inputs. This module calculates from extractable evidence and defined formulas, so a number printed only inside an image still needs visual extraction.

**Interview question. Why use Python for the math if Docwise already has an LLM?** The model can help locate which number the user means. Python applies the same formula every time and can enforce unit rules. The citations let the reader verify the numbers separately from the calculation.

### Module 17 - OCR for scanned PDFs and screenshots

OCR means optical character recognition. A normal PDF page can already contain selectable text. A scan or embedded screenshot can contain the same words as pixels. On upload, Docwise keeps selectable text and uses Windows' local OCR engine to read raster pages and large embedded images. The OCR engine uses an installed Windows language. It does not send page images to a cloud OCR service. Existing uploads need to be uploaded again to add OCR text to their search index.

Each OCR word comes back with its position in the rendered image. Docwise maps those positions back to the PDF page, groups nearby words into rows, saves the recognized text for search, and keeps the coordinates for citations. When someone clicks an OCR citation, the viewer highlights the stored rectangle on a temporary PDF preview. The original file keeps its original bytes.

**Benchmark retest.** Both previously unanswered questions now pass. Page 98 of the mapping workshop shows file sizes of 555 and 8,704 under the File Size heading. Docwise located that column, selected the two smallest file entries, and added them in Python to get 9,259. Page 14 of the Gestalt tutorial shows 21% for time with family and friends in 2010. Cropped OCR and a contrast pass helped recover the small percentage. The answer only uses this result when the year panel and nearby category can be matched. All four citation links produced highlights on the expected PDF pages. This was a two-question retest and does not establish the overall benchmark score after OCR.

**Regression checks.** A PDF containing only an image became searchable and returned a real highlight. A selectable-text PDF still searched and highlighted correctly. Both refused an invented quote and returned the original bytes unchanged. All eight existing hybrid retrieval cases still found their expected pages.

**Interview question. Why keep coordinates as well as OCR text?** The text is for search. The coordinates tell the viewer where that text appeared, so a citation can highlight the number in a screenshot and let the reader check the answer.

### Module 18 - Combine stack evidence across chunks

A broad question can be only partly answered by any one passage. The answer prompt now asks the model to review all supplied passages, keep distinct facts, and cite each fact separately. For a full technology-stack question with clearly labeled components, Docwise collects the components from the requested project section and preserves the source quote for each. This avoids relying on the first ranked passage to represent the entire stack.

The Cross-Domain Resume Projects PDF returned FastAPI and the React/React Flow workflow builder together, along with the agent layer, safety, and observability. A second PDF placed frontend, backend, and database entries on different pages and added neighboring project sections. Docwise returned all three in-scope entries with their original quotes. The eight retrieval checks still passed.

**Interview question. Why can good retrieval still give an incomplete answer?** Search can find multiple passages, yet the model may answer from the first useful one. Check coverage at the answer stage and preserve one source quote per distinct fact.

The phrase "tech used" now takes the same full-stack path as "tech stack." The exact typo-filled Project 3 question returned both React/React Flow and FastAPI with separate quotes. A narrower search-method question still uses the project-scoped method lookup.

### Module 19 - Cited document summaries

Use **Summarize document** or ask naturally for a brief, a recap, the gist, or the main takeaways. Local embeddings turn the question and examples of both summary requests and focused questions into vectors. Cosine similarity compares their meanings. Docwise switches to a whole-document summary when the summary score clears a threshold and beats the focused-question score. It can correct a clear letter swap such as "breif" before the comparison. The dedicated button and explicit summary command also work when local embeddings are unavailable.

FastAPI reads the extracted PDF or DOCX passages in order. For longer documents, it summarizes batches separately before combining the key points. It verifies the quote for each reported point against the source passage and keeps its citation ID. Choosing Gemini for a summary sends extracted document text to Google, as stated in the interface.

**Interview question. How is cosine similarity used twice in Docwise?** For summary intent, it compares the question with examples of what a user might be asking for. For document search, it compares the question with actual document passages to find evidence.

### Module 20 - Questions across documents

Choose **Current document**, **Selected documents**, or **All my documents** before asking a question. In collection mode, FastAPI checks that every file ID belongs to the signed-in user. It searches each file, ranks the pooled passages, and passes relevant evidence with the document name and original source IDs. For a multi-part question, it repeats retrieval separately for each part across the same set of files. A citation carries the document ID as well as the section ID, so two files can both cite page 1 and open independently. Whole-document summaries are available with one file selected.

I tested a question about an equipment location and an inspection time in two separate PDFs. The same answer cited the North Locker in the first file and 10:30 a.m. in the second. Both citations generated a highlight in the correct file. Unselected files stayed outside the results, and requests using another account's file ID were rejected. The frontend build and all eight existing retrieval checks passed.

**Interview question. Why search each part across all selected files?** The location might be in an inventory while the time is in a schedule. Searching each part separately helps both facts reach the answer. Keeping the document and section IDs together lets the citation resolve to the right file and page.

#### Multi-document benchmark follow-up

I selected four benchmark PDFs together and checked both hybrid retrieval and the answers. In the first display-manual test, ordinary relevance ranking put remote-control and electromagnetic-compatibility prose ahead of the actual signal table. The answer path could already verify the table. Collection Find passages now surfaces the same verified source ahead of the ordinary hybrid hits for that part of the question. The manual's physical PDF page 29 came up first on retest and supported 3840 x 2160 at 30 Hz. The other part was supported by the Gestalt tutorial on page 2.

The combined RAPTOR and Gestalt retest returned Gaussian Mixture Models from RAPTOR page 3 and Berlin School of Experimental Psychology from the Gestalt tutorial on page 2. The RAPTOR question named the paper although the supporting prose says "our clustering algorithm." Docwise can match the shorter phrase when the retrieved evidence identifies the same paper. All four citations across the two retests resolved to the intended document and page and produced real highlights.

The single-file Qwen checks found the expected evidence for Gestalt, the NTU admissions deadline tie, and the RAPTOR model and challenge. Two fresh PDFs also passed the single-file and cross-file checks. The mixed absent-detail question kept the verified Gestalt answer and flagged the unverified subscription price. The warranty registration fee and yearly museum membership fee produced no answer claims. A separate fixture confirmed that a subquestion can retain two cited facts and that a coverage pass can add a distinct fact from another chunk.

**Interview question. Why can a table answer be correct even when hybrid search misses the page?** Hybrid search scores how closely a passage matches the words and meaning of the question. A verified table lookup reads rows and columns directly. Docwise now displays that row's source in Find passages so the evidence used to answer is visible there too.


## Adaptive hybrid retrieval and citation checks

**Why change K?** K is how many passages survive retrieval. A fact may need one page. A list may need different pages for each item. Sending more text also makes it easier for a small model to confuse source numbers.

1. BM25 finds keywords. The local all-minilm embedding represents the whole corrected question, or the current subquestion. We compare that vector with each passage using cosine similarity. Both searches run even when an exact word matches.
2. Keep the existing 0.30 floor for semantic candidates. BM25 can independently find a rare name or identifier below that floor. Combine the rankings by weighted reciprocal rank and rerank for nearby terms. Apply project scope before selecting evidence.
3. Keep a small set of hybrid leaders, then expand only when a candidate scores at least 0.35 and stays within the allowed distance of the best cosine score. Skip weak candidates and keep looking. A high cosine score alone cannot prove the answer.

| Question wording | Base allowance | Maximum | Distance from best |
| --- | ---: | ---: | ---: |
| Fact or default | 3 | 5 | 0.08 |
| Explain, why, steps | 5 | 10 | 0.12 |
| List, compare, across | 8 | 20 | 0.18 |

Example — for a factual question with a best score of 0.49, extra passages need at least max(0.35, 0.49 minus 0.08) = 0.41. These are allowances, so zero hits is possible. When embeddings are unavailable only the BM25 leaders remain. Exact repeated text within a file is skipped. The 15,000 UTF-8 byte allowance for passage text approximates prompt size. It is not an exact token count. Multi-file search pools candidates before final selection. Each independent part has its own search. The combined Find passages display caps at 20. Structured table lookups and whole-document summaries have their own paths.

**How did we choose these numbers?** Correct passages scored 0.438 for Gestalt p2, 0.490 for RAPTOR p3, 0.423 for RAPTOR p4 and 0.610 for the display table p29. A 0.70 floor would reject all four semantic hits. The unsupported fee question peaked at 0.343, so we tried 0.35 for expansion. An unrelated planet question still scored 0.453. The margins and caps are initial heuristics tested on a small sample. To tune them further, compare recall, irrelevant hits, citation correctness and latency on separate unseen questions.

**Citation lesson** — a retrieved page can contain the right answer even when the model supplies the wrong ID. For ordinary answers we accept a corrected ID only for a quote of at least eight words found in exactly one other supplied passage of the same file. Line-end hyphenation can be joined for matching. We return the original text for highlighting. This checks source location. A person still needs to judge whether the quote supports the claim.

**Local Qwen comparison** — same six questions, temporary FastAPI database, display manual, Gestalt tutorial, NTU prospectus and RAPTOR. Counts are Find passages results. Multipart answers can call Qwen separately or use structured extraction.

| Question | Previous | Adaptive | Final result |
| --- | ---: | ---: | --- |
| Gestalt origin | 4 | 3 | Berlin School, p2 |
| Why reduce dimensionality? | 5 | 10 | Distance metrics suffer in high dimensions, p4 |
| List RAPTOR techniques | 5 | 13 | GMM p3 and UMAP p4 |
| Gestalt + RAPTOR | 12 | 6 | Both cited correctly |
| Signal + Gestalt | 12 | 9 | 3840 x 2160 at 30 Hz p29 and Berlin School p2 |
| Display warranty registration fee | 8 | 3 | Not mentioned, no citation |

Before the change the explanation failed verification, the list missed GMM, and the fee returned a verification error without inventing a price. Adaptive retrieval alone still missed the first two. Citation repair completed both. All eight final quotes matched the source and the preview highlighted the cited page. Eight existing retrieval examples and four adaptive unit tests passed.

**Interview question — Why combine BM25 and cosine similarity?** BM25 can preserve exact terms such as model numbers. Cosine similarity finds the same idea worded differently. Rank fusion combines them without treating their raw scores as comparable.

**Interview question — Why measure retrieval and answers separately?** Finding the correct page measures retrieval. Returning all supported facts with correct citations measures the rest of the pipeline. RAPTOR showed how these can differ.


### Fresh PDF reasoning tests

Run `python evaluate_pdf_reasoning.py` from backend with local Qwen and all-minilm available. It creates six temporary text PDFs with known facts, signs in to an isolated test database, uploads the PDFs, searches, asks questions and checks the source text and PDF highlights. Run `python -m unittest test_adaptive_retrieval` for the offline selection and citation tests.

- Cinema and shuttle — the first run missed the reason for a venue change and one location in a combined question. Preserve tense when correcting typos, include the original subject for dependent questions and retry empty location, time or reason answers with a focused extraction prompt. The final answers included Cedar Hall, electrical repairs and the library entrance.
- Price exception — the model got 12 dollars right but only cited the price. An explicit standard-rate exception now has a second citation in the same PDF. This rule handles a limited set of price and condition phrases.
- Arithmetic — the model said 3 cm with only the 7 cm source, so the validator rejected it. Supported “how much more/less did” comparisons now extract two measurements, check units and compute the signed difference in Python. Growth was 7 minus 4 = 3 cm. Travel was 12 minus 5 = 7 km. This parser covers selected measurement verbs and sentence forms.
- Missing details — citing unrelated ticket text for an absent parking fee was misleading. Reject unsupported absence statements. Preserve the final shuttle time (11:45 pm) when the parking fee is unknown. The separate workshop registration fee also returned no citation.
- The separate ceramics and timetable examples located Studio B, identified painting as the reason, and found the last campus express at 9 pm.

All five single-file and five multi-file examples passed on rerun. Fifteen citations matched the stored quotes and had highlights on the correct pages. These are synthetic checks with known answers, not an accuracy estimate for arbitrary uploads. The preview test checks for an annotation on the page, not pixel placement.

**Interview question — How do you test reasoning?** Give the system facts on separate pages and a tempting but incorrect default. Check the conclusion, each supporting source and the behavior when a required fact is missing. A correct number by itself can hide a missing source.

import json
import queue
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Form
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

# The heavy pipeline modules (google-generativeai, pymupdf, bs4, ...) are
# imported lazily so the app answers requests as soon as uvicorn starts.
# get_pipeline() is warmed in a background thread right after startup.
_pipeline = None
_pipeline_lock = threading.Lock()


def get_pipeline():
    global _pipeline
    if _pipeline is None:
        with _pipeline_lock:
            if _pipeline is None:
                from body_extractor import extract_body
                from body_replacer import replace_body
                from link_fixer import fix_pdf_links
                from pdf_generator import html_to_pdf
                from resume_optimizer import optimize_resume

                _pipeline = {
                    "extract_body": extract_body,
                    "replace_body": replace_body,
                    "optimize_resume": optimize_resume,
                    "html_to_pdf": html_to_pdf,
                    "fix_pdf_links": fix_pdf_links,
                }
    return _pipeline


@asynccontextmanager
async def lifespan(app):
    threading.Thread(target=get_pipeline, daemon=True).start()
    yield


app = FastAPI(title="Resume AI", lifespan=lifespan)

app.mount("/static", StaticFiles(directory="static"), name="static")
app.mount("/generated", StaticFiles(directory="generated"), name="generated")

NO_CACHE_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0",
}


@app.get("/health")
def health():
    return JSONResponse(
        {
            "status": "ok",
            "engine": "ready" if _pipeline is not None else "warming",
        },
        headers={"Cache-Control": "no-store"},
    )


@app.get("/", response_class=HTMLResponse)
def home():
    with open("static/index.html", encoding="utf-8") as f:
        return HTMLResponse(f.read(), headers=NO_CACHE_HEADERS)


@app.get("/download")
def download_pdf():
    return FileResponse(
        "generated/updated_resume.pdf",
        media_type="application/pdf",
        filename="Nikhil_Mahadik_Resume.pdf",
        headers=NO_CACHE_HEADERS,
    )


@app.post("/generate-stream")
def generate_resume_stream(job_description: str = Form(...)):
    def event_stream():
        q = queue.Queue()

        def progress_callback(step_id, progress, message, extra=None):
            payload = {
                "status": "progress",
                "step": step_id,
                "progress": progress,
                "message": message,
            }
            if extra and isinstance(extra, dict):
                payload.update(extra)
            q.put(payload)

        def worker():
            try:
                pipe = get_pipeline()

                q.put({
                    "status": "progress",
                    "step": "init",
                    "progress": 5,
                    "message": "Loading master resume and parsing structure...",
                })

                with open("resumes/master_resume.html", encoding="utf-8") as f:
                    html = f.read()

                body = pipe["extract_body"](html)

                opt_result = pipe["optimize_resume"](
                    body,
                    job_description,
                    progress_callback=progress_callback,
                )

                if isinstance(opt_result, dict):
                    updated_body = opt_result.get("html", "")
                    ats_score = opt_result.get("ats_score", 0)
                    initial_score = opt_result.get("initial_score", 0)
                    iterations = opt_result.get("iterations", 1)
                    score_history = opt_result.get("score_history", [])
                    breakdown = opt_result.get("breakdown", {})
                    feedback = opt_result.get("feedback", "")
                    missing_keywords = opt_result.get("missing_keywords", [])
                else:
                    updated_body = opt_result
                    ats_score, initial_score, iterations = 80, 70, 1
                    score_history, breakdown, feedback, missing_keywords = [70, 80], {}, "", []

                q.put({
                    "status": "progress",
                    "step": "assembly",
                    "progress": 90,
                    "message": "Reconstructing HTML document...",
                })

                updated_html = pipe["replace_body"](html, body, updated_body)

                output_html = "generated/updated_resume.html"
                output_pdf = "generated/updated_resume.pdf"

                with open(output_html, "w", encoding="utf-8") as f:
                    f.write(updated_html)

                q.put({
                    "status": "progress",
                    "step": "pdf",
                    "progress": 95,
                    "message": "Rendering PDF & calibrating hyperlinks...",
                })

                pipe["html_to_pdf"](output_html, output_pdf)
                pipe["fix_pdf_links"](output_html, output_pdf)

                q.put({
                    "status": "complete",
                    "progress": 100,
                    "message": f"Resume optimization complete! Final ATS Score: {ats_score}/100",
                    "download_url": "/download",
                    "preview_url": "/generated/updated_resume.pdf",
                    "ats_score": ats_score,
                    "initial_score": initial_score,
                    "iterations": iterations,
                    "score_history": score_history,
                    "breakdown": breakdown,
                    "feedback": feedback,
                    "missing_keywords": missing_keywords,
                })

            except Exception as e:
                print(f"Error during stream generation: {e}")
                q.put({
                    "status": "error",
                    "message": str(e),
                })
            finally:
                q.put(None)

        # Open the stream immediately so the browser gets headers without
        # waiting for the (possibly slow) first pipeline step.
        yield "data: " + json.dumps({
            "status": "progress",
            "step": "init",
            "progress": 3,
            "message": "Connected. Preparing the optimization engine...",
        }) + "\n\n"

        threading.Thread(target=worker, daemon=True).start()

        while True:
            try:
                item = q.get(timeout=15)
            except queue.Empty:
                # Comment heartbeat keeps proxies/browsers from closing the
                # SSE connection during long LLM calls.
                yield ": keep-alive\n\n"
                continue
            if item is None:
                break
            yield f"data: {json.dumps(item)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/generate")
def generate_resume(job_description: str = Form(...)):
    try:
        pipe = get_pipeline()

        print("=" * 60)
        print("STEP 1 - Request Received")
        print("=" * 60)

        with open("resumes/master_resume.html", encoding="utf-8") as f:
            html = f.read()

        print("✓ Master resume loaded")

        body = pipe["extract_body"](html)
        print("✓ Body extracted")

        opt_result = pipe["optimize_resume"](body, job_description)
        updated_body = opt_result.get("html", "") if isinstance(opt_result, dict) else opt_result
        print("✓ Resume optimized")

        updated_html = pipe["replace_body"](html, body, updated_body)
        print("✓ HTML reconstructed")

        output_html = "generated/updated_resume.html"
        output_pdf = "generated/updated_resume.pdf"

        with open(output_html, "w", encoding="utf-8") as f:
            f.write(updated_html)

        print("✓ HTML saved")

        pipe["html_to_pdf"](output_html, output_pdf)
        pipe["fix_pdf_links"](output_html, output_pdf)
        print("✓ PDF generated")

        return FileResponse(
            output_pdf,
            media_type="application/pdf",
            filename="Nikhil_Mahadik_Resume.pdf",
            headers=NO_CACHE_HEADERS,
        )

    except Exception as e:
        print("=" * 60)
        print("ERROR")
        print("=" * 60)
        print(e)

        return {
            "success": False,
            "error": str(e),
        }

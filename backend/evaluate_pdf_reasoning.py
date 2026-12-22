"""Run from backend with local Ollama. All test PDFs and records are temporary."""
import json, sys
sys.stdout.reconfigure(encoding="utf-8")
from pathlib import Path
from tempfile import TemporaryDirectory
import pymupdf
from fastapi.testclient import TestClient
from app import database, main, sources

def synthetic(lines):
    with pymupdf.open() as pdf:
        for text in lines:
            page=pdf.new_page()
            page.insert_textbox(pymupdf.Rect(40,40,550,750),text)
        return pdf.tobytes()

def upload(client,name,data):
    res=client.post("/api/documents",files={"file":(name,data,"application/pdf")})
    res.raise_for_status()
    print("UPLOAD",name,res.json()["chunk_count"],flush=True)
    return res.json()["id"]

def check(client,ids,kind,key,question):
    body={"question":question,"provider":"qwen"}
    if len(ids)>1:
        body["document_ids"]=ids
        retrieved=client.post("/api/documents/search",json=body)
        answer=client.post("/api/documents/answer",json=body)
    else:
        retrieved=client.get(f"/api/documents/{ids[0]}/search",params={"question":question,"mode":"hybrid"})
        answer=client.post(f"/api/documents/{ids[0]}/answer",json=body)
    retrieved.raise_for_status()
    answer.raise_for_status()
    result=answer.json()
    validations=[]
    for claim in result.get("claims",[]):
        document_id=claim.get("document_id",ids[0])
        url=f"/api/documents/{document_id}/sources/{claim['section_id']}"
        actual=client.get(url)
        actual.raise_for_status()
        detail=actual.json()
        page=detail["page_number"]
        exact=" ".join(claim["quote"].split()) in " ".join(detail["sections"][0]["text"].split())
        preview=client.post(url+"/pdf-preview",json={"quote":claim["quote"]})
        highlight=False
        if preview.status_code==200:
            with pymupdf.open(stream=preview.content,filetype="pdf") as file:
                highlight=any(file[page-1].annots())
        validations.append([detail["filename"],page,claim["sentence"],exact,highlight])
    expected = {
        "exception": [("cinema.pdf",2,"cedar"),("cinema.pdf",2,"repair")],
        "price": [("cinema.pdf",1,"12"),("cinema.pdf",3,"without")],
        "difference": [("botany.pdf",1,"4 cm"),("botany.pdf",2,"7 cm")],
        "cross": [("cinema.pdf",2,"cedar"),("transit.pdf",2,"library")],
        "partial": [("transit.pdf",2,"11:45")],
        "venue": [("program.pdf",2,"studio b"),("program.pdf",2,"paint")],
        "travel": [("sports.pdf",1,"5 km"),("sports.pdf",2,"12 km")],
        "campus": [("program.pdf",2,"studio b"),("timetable.pdf",2,"9 pm")],
        "absent": [], "registration": [],
    }[key]
    assert all(exact and highlight for _,_,_,exact,highlight in validations), validations
    for name,number,term in expected:
        assert any(n==name and p==number and term in s.lower() for n,p,s,_,_ in validations), (key,result)
    if not expected:
        assert not validations and result.get("status")=="not_mentioned", result
    if key=="partial":
        assert result.get("status")=="partial" and len(validations)==1, result
    if key in ("difference","travel"):
        assert ("= 3 cm." if key=="difference" else "= 7 km.") in result["message"], result
    print(json.dumps({"key":key,"kind":kind,"q":question,
                      "hits":[p["page_number"] for p in retrieved.json()],
                      "claims":validations,"message":result.get("message"),"status":result.get("status")}),flush=True)

with TemporaryDirectory() as tmp:
    database.DATABASE_PATH=Path(tmp)/"benchmark.db"
    main.UPLOAD_DIRECTORY=sources.UPLOAD_DIRECTORY=Path(tmp)/"uploads"
    with TestClient(main.app) as client:
        auth={"username":"benchmark-run","password":"Bench.123"}
        client.post("/api/auth/signup",json=auth).raise_for_status()
        client.post("/api/auth/login",json=auth).raise_for_status()
        cases=[
        ("cinema.pdf",["Festival operations guide. Standard movie screenings take place in the Orion Hall. Tickets cost 12 dollars.","The midnight screening moves to Cedar Hall because Orion Hall closes for electrical repairs. All other shows keep their original venue.","Midnight screening tickets cost 9 dollars for students with a college ID. Visitors without an ID pay the standard price."]),
        ("transit.pdf",["Festival shuttle service. Daytime buses depart from North Gate every 20 minutes.","After 10 pm, the festival shuttle departs from the library entrance. The final shuttle leaves at 11:45 pm."]),
        ("botany.pdf",["Greenhouse experiment. The control group received plain water and grew 4 cm in one week.","The treatment group received compost tea and grew 7 cm in one week. Each group had 20 plants."])]
        a,b,c=[upload(client,n,synthetic(lines)) for n,lines in cases]
        for group,key,q in [
          ([a],"exception","Where is the midnight screening and why was it moved?"),
          ([a],"price","How much does a student without an ID pay for the midnight screening?"),
          ([c],"difference","How much more did the treatment group grow than the control group?"),
          ([a,b,c],"cross","Where is the midnight screening, and where does the festival shuttle depart after 10 pm?"),
          ([a,b,c],"partial","When does the final shuttle leave, and what is the festival parking fee?"),
          ([a,b,c],"absent","What is the festival parking fee?")]:
            check(client,group,len(group),key,q)

with TemporaryDirectory() as tmp:
    database.DATABASE_PATH=Path(tmp)/"benchmark.db"
    main.UPLOAD_DIRECTORY=sources.UPLOAD_DIRECTORY=Path(tmp)/"uploads"
    with TestClient(main.app) as client:
        auth={"username":"benchmark-run","password":"Bench.123"}
        client.post("/api/auth/signup",json=auth).raise_for_status()
        client.post("/api/auth/login",json=auth).raise_for_status()
        cases=[
        ("sports.pdf",["River club training. The junior team traveled 5 km in May.","The senior team traveled 12 km in May."]),
        ("program.pdf",["Workshops normally use the gallery.","The ceramics workshop takes place in Studio B because the gallery is being painted."]),
        ("timetable.pdf",["The campus express leaves from East Station at 6 pm.","The last campus express leaves at 9 pm."])]
        a,b,c=[upload(client,n,synthetic(lines)) for n,lines in cases]
        for group,key,q in [
          ([a],"travel","How much more did the senior team travel than the junior team?"),
          ([b],"venue","Where is the ceramics workshop and why is it there?"),
          ([a,b,c],"campus","Where is the ceramics workshop, and when does the last campus express leave?"),
          ([a,b,c],"registration","What is the workshop registration fee?")]:
            check(client,group,len(group),key,q)

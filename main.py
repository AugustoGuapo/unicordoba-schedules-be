from typing import List
from fastapi import FastAPI, UploadFile
from pydantic import BaseModel
import re
import html
from bs4 import BeautifulSoup

app = FastAPI()

class Schedule(BaseModel):
    code: str | None
    name: str | None
    day: str | None
    hours: str | None
    classroom: str | None
    teacher_id: str | None
    teacher_name: str | None
    group: str | None

@app.get("/")
def read_root():
    return {"status": "OK"}

@app.post("/schedules/parser")
def parse_schedule(file: UploadFile) -> List[Schedule]:
    if file.size / (1024 * 1024) > 1:
        return []
    raw = file.file.read().decode("utf-8", errors="replace")
    source = _clean_view_source_to_html(raw)
    parsed = _parse_horario_from_html(source)
    return parsed




def _clean_view_source_to_html(raw):
    # El "view-source" de Chrome contiene muchas etiquetas de resaltado; las quitamos
    plain = re.sub(r"<[^>]+>", "", raw)
    source = html.unescape(plain)
    return source


def _parse_horario_from_html(source) -> List[Schedule]:
    soup = BeautifulSoup(source, "html.parser")
    # buscar la tabla que contiene "Horario - Materia"
    table = None
    for t in soup.find_all("table"):
        if t.find(
            lambda tag: tag.name in ["td", "th"]
            and tag.get_text(strip=True)
            and "Materia" in tag.get_text()
        ):
            table = t
            break
    if not table:
        raise RuntimeError("No se encontró la tabla 'Horario - Materia' en el HTML.")

    # localizar índice de la fila cabecera (primera celda exactamente 'Materia')
    rows = table.find_all("tr")
    header_idx = None
    header_texts = None
    for i, tr in enumerate(rows):
        first = tr.find(["td", "th"])
        if first and first.get_text(strip=True) == "Materia":
            header_idx = i
            header_texts = [td.get_text(strip=True) for td in tr.find_all(["td", "th"])]
            header_texts = [
                t.replace("Mi�rcoles", "Miércoles").replace("S�bado", "Sábado")
                for t in header_texts
            ]
            break
    if header_idx is None:
        raise RuntimeError("No se encontró la fila de cabecera 'Materia'.")

    # procesar filas que tengan al menos tantas celdas como días (fila tipo con 9 <td> en el HTML original)
    schedules = []
    for i in range(header_idx + 1, len(rows)):
        tr = rows[i]
        tds = tr.find_all("td")
        if len(tds) < len(header_texts):
            continue
        # normalizar: usar solo las primeras len(header_texts) celdas
        tds = tds[: len(header_texts)]
        # metadata materia en tds[0]
        materia_text = tds[0].get_text(separator="\n", strip=True)
        # código
        code = None
        m = re.search(r"\b[A-Z]{1,3}\d{5,6}\b", materia_text)
        if m:
            code = m.group(0)
        else:
            m2 = re.search(r"\b\d{5,6}\b", materia_text)
            if m2:
                code = m2.group(0)
        # grupo
        g = re.search(r"Grupo\s*[:\-]?\s*(\d+)", materia_text, flags=re.IGNORECASE)
        group = g.group(1) if g else None
        # nombre: primera línea razonable
        lines = [ln.strip() for ln in materia_text.splitlines() if ln.strip()]
        name_candidates = [
            ln
            for ln in lines
            if not re.match(r"^\[.*\]$", ln)
            and not re.match(r"^[A-Z]{0,3}\d{5,6}$", ln)
            and "Grupo" not in ln
        ]
        name = name_candidates[0] if name_candidates else None

        # parsear columnas de días
        for col_idx in range(1, len(header_texts)):
            td = tds[col_idx]
            td_text = td.get_text(separator="\n", strip=True)
            if not td_text:
                continue
            hours = None
            classroom = None
            teacher_id = None
            teacher_name = None
            mh = re.search(r"(\d{2}:\d{2}\s*-\s*\d{2}:\d{2})", td_text)
            if mh:
                hours = mh.group(1).replace(" ", "")
            mc = re.search(r"\b\d{1,2}-\d{3}\b", td_text)  # aula con formato N-NNN
            if mc:
                classroom = mc.group(0)
            mt = re.search(r"\b(\d{6,10})\b", td_text)
            if mt:
                teacher_id = mt.group(1)
            for ln in td_text.splitlines():
                ln = ln.strip()
                if not ln or "DO" in ln:
                    continue
                if re.search(r"[A-Za-zÁÉÍÓÚÑ]", ln) and not re.match(
                    r"\d{2}-\d{2}-\d{4}", ln
                ):
                    if not re.match(r"^[A-Z]{0,3}\d{5,6}$", ln):
                        teacher_name = ln
                        break
            if hours or classroom or teacher_name:
                schedules.append(
                    Schedule(
                        code=code,
                        name=name,
                        day=header_texts[col_idx],
                        hours=hours,
                        classroom=classroom,
                        teacher_id=teacher_id,
                        teacher_name=teacher_name,
                        group=group,
                    )
                )
    return _deduplicate_schedules(schedules)


def _deduplicate_schedules(schedules: List[Schedule]) -> List[Schedule]:
    output = []
    for i in schedules:
        if i.code in [j.code for j in output]:
            continue
        output.append(i)
    return output
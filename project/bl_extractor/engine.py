import os
import json
import re
from typing import List, Tuple, Optional, Dict, Any


import pymupdf


try:
    import pytesseract
    from PIL import Image
except ImportError:
    pytesseract = None
    Image = None

from .models import DocumentData, PageData, TextBlock


class SharedExtractionEngine:
    """
    محرك الاستخراج المشترك (الخطوة 1):
    - يستخرج النص الأصلي (Native) مع الإحداثيات باستخدام PyMuPDF.
    - يستخرج النص عبر OCR مع الإحداثيات باستخدام Tesseract عند الحاجة أو دائماً للمقارنة.
    - يدعم أيضاً التحميل من مخرجات مسبقة (JSON / TXT) للمقارنة والاختبار.
    """

    def __init__(
        self,
        tesseract_cmd: Optional[str] = None,
        ocr_dpi: int = 250,
        always_run_ocr: bool = True,
        min_native_alnum_chars: int = 60,
    ):
        self.ocr_dpi = ocr_dpi
        self.always_run_ocr = always_run_ocr
        self.min_native_alnum_chars = min_native_alnum_chars
        if tesseract_cmd and pytesseract is not None:
            pytesseract.pytesseract.tesseract_cmd = tesseract_cmd

    @staticmethod
    def _normalize_bbox(
        bbox: Tuple[float, float, float, float], width: float, height: float
    ) -> Tuple[float, float, float, float]:
        w = max(width, 1.0)
        h = max(height, 1.0)
        x0, y0, x1, y1 = bbox
        return (
            round(max(0.0, min(1.0, x0 / w)), 5),
            round(max(0.0, min(1.0, y0 / h)), 5),
            round(max(0.0, min(1.0, x1 / w)), 5),
            round(max(0.0, min(1.0, y1 / h)), 5),
        )

    def extract_pdf(self, pdf_path: str) -> DocumentData:
       
        if not os.path.exists(pdf_path):
            raise FileNotFoundError(f"الملف غير موجود: {pdf_path}")

        doc_data = DocumentData(
            file_name=os.path.basename(pdf_path),
            file_path=os.path.abspath(pdf_path),
        )

        pdf = pymupdf.open(pdf_path)
        try:
            for page_idx in range(len(pdf)):
                page = pdf[page_idx]
                page_num = page_idx + 1
                rect = page.rect
                width = float(rect.width)
                height = float(rect.height)

                native_blocks = self._extract_native_page(page, page_num, width, height)
                native_text = self._blocks_to_reading_text(native_blocks)

                clean_native_len = len("".join(c for c in native_text if c.isalnum()))
                need_ocr = self.always_run_ocr or (
                    clean_native_len < self.min_native_alnum_chars
                )

                ocr_blocks: List[TextBlock] = []
                ocr_text = ""
                if need_ocr:
                    ocr_blocks = self._extract_ocr_page(page, page_num)
                    ocr_text = self._blocks_to_reading_text(ocr_blocks)

                doc_data.pages.append(
                    PageData(
                        page_num=page_num,
                        width=width,
                        height=height,
                        native_blocks=native_blocks,
                        ocr_blocks=ocr_blocks,
                        native_text=native_text,
                        ocr_text=ocr_text,
                    )
                )
        finally:
            pdf.close()

        return doc_data

    @staticmethod
    def _split_native_line(raw: str, bbox: Tuple[float, float, float, float]):
        """
        تقسيم سطر نصي أصلي مبطّن بمسافات (3 فأكثر) إلى مقاطع منفصلة تمثل خلايا الجدول،
        مع توزيع الإحداثيات الأفقية تناسبياً على أماكن المقاطع داخل السطر.
        """
        x0, y0, x1, y1 = bbox
        total = max(len(raw), 1)
        width = x1 - x0
        pieces = []
        for m in re.finditer(r"\S+(?:[ \t]{1,2}\S+)*", raw):
            txt = m.group(0).strip()
            if not txt:
                continue
            px0 = x0 + width * (m.start() / total)
            px1 = x0 + width * (m.end() / total)
            pieces.append((txt, (px0, y0, px1, y1)))
        return pieces

    def _extract_native_page(
        self, page: Any, page_num: int, width: float, height: float
    ) -> List[TextBlock]:
        """استخراج أسطر النص الأصلي من قاموس PyMuPDF مع الإحداثيات وفصل الخلايا المتجاورة."""
        blocks_out: List[TextBlock] = []
        page_dict = page.get_text("dict")
        for block in page_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                spans = line.get("spans", [])
                if not spans:
                    continue
                raw_text = "".join(sp.get("text", "") for sp in spans)
                if not raw_text.strip():
                    continue
                bbox_raw = line.get("bbox", (0.0, 0.0, 0.0, 0.0))
                bbox = tuple(float(v) for v in bbox_raw)
                if re.search(r"\S\s{3,}\S", raw_text):
                    pieces = self._split_native_line(raw_text, bbox)
                else:
                    pieces = [(raw_text.strip(), bbox)]
                for txt, bb in pieces:
                    blocks_out.append(
                        TextBlock(
                            text=txt,
                            bbox=bb,
                            norm_bbox=self._normalize_bbox(bb, width, height),
                            source="native",
                            page_num=page_num,
                            confidence=1.0,
                        )
                    )

        blocks_out.sort(key=lambda b: (round(b.ny0, 3), b.nx0))
        return blocks_out

    _NOISE_SYMBOLS = set("®°©|_~[]{}=«»§¢‘“”`^<>\\")

    @classmethod
    def _is_noise_word(cls, text: str, conf: float) -> bool:
        """استبعاد شوائب OCR: رموز مفردة، حروف قصيرة منخفضة الثقة، أشباه الأختام والعلامات المائية."""
        if all((ch in cls._NOISE_SYMBOLS) or not ch.isalnum() and ch not in "/*:-.,+&()#%" for ch in text):
            return True
        if len(text) <= 2 and conf < 0.35 and not any(ch.isdigit() for ch in text):
            return True
        if len(text) == 1 and text.islower() and conf < 0.8:
            return True
        return False

    def _extract_ocr_page(self, page: Any, page_num: int) -> List[TextBlock]:
        """
        OCR بالإحداثيات: نعيد تجميع الكلمات بأنفسنا في أسطر حسب الإحداثي الرأسي، ثم نقسم كل سطر
        إلى مقاطع عند الفجوات الأفقية الكبيرة (حدود خلايا الجدول) وعند ترقيم الخانات (7. 8. ..)،
        كي لا تندمج السفينة والرحلة والميناء وعناوين الخانات المتجاورة في كتلة واحدة.
        """
        if pytesseract is None or Image is None:
            return []

        zoom = self.ocr_dpi / 72.0
        matrix = pymupdf.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=matrix, alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        img_w = float(pix.width)
        img_h = float(pix.height)

        data = pytesseract.image_to_data(
            img, lang="eng", output_type=pytesseract.Output.DICT
        )

        words: List[Dict[str, Any]] = []
        for i in range(len(data.get("text", []))):
            word = (data["text"][i] or "").strip()
            if not word:
                continue
            try:
                conf = float(data["conf"][i])
            except (ValueError, TypeError):
                conf = -1.0
            if conf < 0:
                continue
            if self._is_noise_word(word, conf / 100.0):
                continue
            left, top = float(data["left"][i]), float(data["top"][i])
            w, h = float(data["width"][i]), float(data["height"][i])
            words.append(
                {
                    "text": word, "left": left, "top": top,
                    "right": left + w, "bottom": top + h,
                    "h": max(h, 1.0), "cy": top + h / 2.0, "conf": conf / 100.0,
                }
            )

        # 1) تجميع الكلمات في أسطر بصرية
        words.sort(key=lambda w: (w["cy"], w["left"]))
        lines: List[Dict[str, Any]] = []
        for w in words:
            placed = False
            for ln in reversed(lines[-8:]):
                if abs(w["cy"] - ln["cy"]) <= 0.55 * min(w["h"], ln["h"]):
                    ln["words"].append(w)
                    n = len(ln["words"])
                    ln["cy"] = (ln["cy"] * (n - 1) + w["cy"]) / n
                    placed = True
                    break
            if not placed:
                lines.append({"cy": w["cy"], "h": w["h"], "words": [w]})

        # 2) تقسيم كل سطر إلى مقاطع (خلايا)
        num_label_re = re.compile(r"^(?:\d{1,2}[\.,]|\(\d{1,2}\))$")
        blocks_out: List[TextBlock] = []
        for ln in lines:
            ws = sorted(ln["words"], key=lambda w: w["left"])
            heights = sorted(w["h"] for w in ws)
            med_h = heights[len(heights) // 2]
            gap_thr = 1.8 * med_h
            segments: List[List[Dict[str, Any]]] = [[ws[0]]]
            for prev, cur in zip(ws, ws[1:]):
                gap = cur["left"] - prev["right"]
                nxt_is_label_num = bool(num_label_re.match(cur["text"])) and prev["text"].upper().rstrip(".") not in ("NO", "NOS")
                if gap > gap_thr or nxt_is_label_num:
                    segments.append([cur])
                else:
                    segments[-1].append(cur)
            for seg in segments:
                text = " ".join(w["text"] for w in seg).strip()
                if not text:
                    continue
                bbox = (
                    min(w["left"] for w in seg), min(w["top"] for w in seg),
                    max(w["right"] for w in seg), max(w["bottom"] for w in seg),
                )
                avg_conf = sum(w["conf"] for w in seg) / len(seg)
                blocks_out.append(
                    TextBlock(
                        text=text, bbox=bbox,
                        norm_bbox=self._normalize_bbox(bbox, img_w, img_h),
                        source="ocr", page_num=page_num,
                        confidence=round(avg_conf, 4),
                    )
                )

        blocks_out.sort(key=lambda b: (round(b.ny0, 3), b.nx0))
        return blocks_out

    @staticmethod
    def _blocks_to_reading_text(blocks: List[TextBlock]) -> str:
        """دمج الكتل القريبة رأسياً في سطور مقروءة مرتبة من الأعلى إلى الأسفل."""
        if not blocks:
            return ""
        sorted_blocks = sorted(blocks, key=lambda b: (b.ny0, b.nx0))
        lines: List[List[TextBlock]] = []
        for blk in sorted_blocks:
            if not lines:
                lines.append([blk])
                continue
            prev_line = lines[-1]
            prev_y = sum(item.center_y for item in prev_line) / len(prev_line)
            if abs(blk.center_y - prev_y) <= 0.006:
                prev_line.append(blk)
            else:
                lines.append([blk])

        rendered = []
        for line in lines:
            line.sort(key=lambda b: b.nx0)
            rendered.append(" ".join(b.text for b in line))
        return "\n".join(rendered)

    @classmethod
    def load_from_extracted_text_dump(cls, txt_path: str, json_path: Optional[str] = None) -> Dict[str, DocumentData]:
        """
        محمّل مساعد لاختبار التصنيف والاستخراج على ملفات النصوص المجمّعة (all_extracted_text.txt)
        مع دمج الإحداثيات الحقيقية من combined_extraction_results.json متى توفرت.
        """
        json_coords_map: Dict[Tuple[str, int, str], List[Dict[str, Any]]] = {}
        if json_path and os.path.exists(json_path):
            with open(json_path, "r", encoding="utf-8", errors="ignore") as jf:
                raw_json = jf.read()
            # محاولة قراءة JSON حتى لو كان مقطوعاً في نهايته
            try:
                parsed = json.loads(raw_json)
            except json.JSONDecodeError:
                parsed = cls._recover_truncated_json(raw_json)

            if isinstance(parsed, list):
                for doc_entry in parsed:
                    fname = doc_entry.get("file_name", "")
                    for p in doc_entry.get("pages", []):
                        pnum = int(p.get("page_num", 1))
                        w = float(p.get("width", 595.0) or 595.0)
                        h = float(p.get("height", 842.0) or 842.0)
                        json_coords_map[(fname, pnum, "meta")] = [{"width": w, "height": h}]
                        json_coords_map[(fname, pnum, "native")] = p.get("native", [])
                        json_coords_map[(fname, pnum, "ocr")] = p.get("ocr", [])

        with open(txt_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()

        doc_splits = re.split(r"={40,}\s*DOCUMENT:\s*([^\n=]+)\s*={40,}", content)
        docs: Dict[str, DocumentData] = {}
        for i in range(1, len(doc_splits), 2):
            fname = doc_splits[i].strip()
            body = doc_splits[i + 1]
            doc = DocumentData(file_name=fname, file_path=fname)

            page_splits = re.split(r"-{15,}\s*PAGE\s+(\d+)\s*-{15,}", body)
            for j in range(1, len(page_splits), 2):
                pnum = int(page_splits[j])
                pbody = page_splits[j + 1]

                native_match = re.search(
                    r"\[NATIVE TEXT\]\s*(.*?)(?=\[OCR TEXT\]|$)",
                    pbody,
                    flags=re.DOTALL,
                )
                ocr_match = re.search(
                    r"\[OCR TEXT\]\s*(.*)$",
                    pbody,
                    flags=re.DOTALL,
                )
                native_str = (native_match.group(1).strip() if native_match else "")
                ocr_str = (ocr_match.group(1).strip() if ocr_match else "")
                if native_str == "(EMPTY)":
                    native_str = ""
                if ocr_str == "(EMPTY)":
                    ocr_str = ""

                meta = json_coords_map.get((fname, pnum, "meta"), [{"width": 595.0, "height": 842.0}])[0]
                width = meta["width"]
                height = meta["height"]

                native_blocks = cls._build_blocks_from_json_or_lines(
                    json_coords_map.get((fname, pnum, "native"), []),
                    native_str,
                    "native",
                    pnum,
                    width,
                    height,
                )
                ocr_blocks = cls._build_blocks_from_json_or_lines(
                    json_coords_map.get((fname, pnum, "ocr"), []),
                    ocr_str,
                    "ocr",
                    pnum,
                    width,
                    height,
                )

                doc.pages.append(
                    PageData(
                        page_num=pnum,
                        width=width,
                        height=height,
                        native_blocks=native_blocks,
                        ocr_blocks=ocr_blocks,
                        native_text=native_str,
                        ocr_text=ocr_str,
                    )
                )
            docs[fname] = doc
        return docs

    @classmethod
    def _build_blocks_from_json_or_lines(
        cls,
        json_items: List[Dict[str, Any]],
        fallback_text: str,
        source: str,
        page_num: int,
        width: float,
        height: float,
    ) -> List[TextBlock]:
        blocks: List[TextBlock] = []
        if json_items:
            for item in json_items:
                txt = (item.get("text") or "").strip()
                bb = item.get("bbox")
                if not txt or not bb or len(bb) != 4:
                    continue
                bbox = (float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3]))
                norm_bbox = cls._normalize_bbox(bbox, width, height)
                blocks.append(
                    TextBlock(
                        text=txt,
                        bbox=bbox,
                        norm_bbox=norm_bbox,
                        source=source,
                        page_num=page_num,
                        confidence=float(item.get("confidence", 1.0)),
                    )
                )
            return blocks

        # في حال عدم توفر JSON للصفحة، نولّد إحداثيات نسبية متدرجة حسب ترتيب الأسطر
        lines = [ln.strip() for ln in fallback_text.splitlines() if ln.strip()]
        total = max(len(lines), 1)
        for idx, ln in enumerate(lines):
            ny0 = round(idx / total, 5)
            ny1 = round((idx + 0.85) / total, 5)
            bbox = (20.0, ny0 * height, width - 20.0, ny1 * height)
            blocks.append(
                TextBlock(
                    text=ln,
                    bbox=bbox,
                    norm_bbox=(0.03, ny0, 0.97, ny1),
                    source=source,
                    page_num=page_num,
                    confidence=0.95 if source == "native" else 0.85,
                )
            )
        return blocks

    @staticmethod
    def _recover_truncated_json(raw_json: str) -> List[Dict[str, Any]]:
        """استرجاع أكبر جزء صالح من ملف JSON مقطوع."""
        idx = raw_json.rfind("}")
        while idx > 0:
            candidate = raw_json[: idx + 1]
            # محاولة إغلاق الأقواس المفتوحة
            open_braces = candidate.count("{") - candidate.count("}")
            open_brackets = candidate.count("[") - candidate.count("]")
            if open_braces >= 0 and open_brackets >= 0:
                closed = candidate + ("}" * open_braces) + ("]" * open_brackets)
                try:
                    data = json.loads(closed)
                    if isinstance(data, list):
                        return data
                except json.JSONDecodeError:
                    pass
            idx = raw_json.rfind("}", 0, idx)
        return []

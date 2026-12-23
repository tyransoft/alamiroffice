from ..models import DocumentData, ExtractionResult
from .cosco import extract_cosco


def extract_pattern_3_cosco_2page(doc: DocumentData) -> ExtractionResult:
    """النمط 3: COSCO صفحتان (bill2, bill3). المنطق مشترك في cosco.py."""
    return extract_cosco(
        doc,
        pattern_id="PATTERN_3_COSCO_2PAGE_OCR",
        pattern_name="النمط 3: نموذج COSCO المرقم لصفحتين (قائمة سيارات أولية + ملاحق/شروط)",
        confidence=0.92,
    )

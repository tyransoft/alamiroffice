from ..models import DocumentData, ExtractionResult
from .cosco import extract_cosco


def extract_pattern_4_cosco_multi(doc: DocumentData) -> ExtractionResult:
    """النمط 4: COSCO متعدد الصفحات (bill4). المنطق مشترك في cosco.py."""
    return extract_cosco(
        doc,
        pattern_id="PATTERN_4_COSCO_MULTI_VEHICLES",
        pattern_name="النمط 4: بوليصة COSCO متعددة الصفحات مزدحمة بالسيارات (قائمة طويلة + شروط)",
        confidence=0.96,
    )

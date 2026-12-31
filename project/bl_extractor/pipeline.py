from typing import Callable, Dict
from .models import DocumentData, ExtractionResult, PatternClassification
from .classifier import classify_bill_pattern
from .validator import finalize_and_validate
from .extractors import (
    extract_pattern_1_sidra,
    extract_pattern_2_evergreen,
    extract_pattern_3_cosco_2page,
    extract_pattern_4_cosco_multi,
    extract_pattern_5_akkon,
    extract_pattern_6_arkas,
    extract_pattern_7_medkon,
    extract_pattern_8_akkon_release,
)

PATTERN_DISPATCHER: Dict[str, Callable[[DocumentData], ExtractionResult]] = {
    "PATTERN_1_SIDRA_GENERAL": extract_pattern_1_sidra,
    "PATTERN_2_EVERGREEN_VEHICLES": extract_pattern_2_evergreen,
    "PATTERN_3_COSCO_2PAGE_OCR": extract_pattern_3_cosco_2page,
    "PATTERN_4_COSCO_MULTI_VEHICLES": extract_pattern_4_cosco_multi,
    "PATTERN_5_AKKON_ATTACHED_SPEC": extract_pattern_5_akkon,
    "PATTERN_6_ARKAS_DENSE_TERMS": extract_pattern_6_arkas,
    "PATTERN_7_MEDKON": extract_pattern_7_medkon,
    "PATTERN_8_AKKON_RELEASE": extract_pattern_8_akkon_release,
}


def process_document(doc: DocumentData) -> tuple[PatternClassification, ExtractionResult]:
    """تصنيف البوليصة ثم توجيهها إلى مستخرج النمط الخاص بها والتحقق من النتائج."""
    classification = classify_bill_pattern(doc)
    extractor_fn = PATTERN_DISPATCHER.get(classification.pattern_id)
    if extractor_fn is None:
        raw_result = ExtractionResult(
            file_name=doc.file_name,
            pattern_id=classification.pattern_id,
            pattern_name=classification.pattern_name,
            pattern_confidence=classification.confidence,
        )
    else:
        raw_result = extractor_fn(doc)
        raw_result.pattern_confidence = classification.confidence

    final_result = finalize_and_validate(raw_result)
    return classification, final_result

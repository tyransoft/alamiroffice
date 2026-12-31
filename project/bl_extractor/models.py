from dataclasses import dataclass, field, asdict
from typing import List, Dict, Optional, Tuple, Any


@dataclass
class TextBlock:
    """يمثل كتلة نصية مع إحداثياتها الأصلية والنسبية (0.0 إلى 1.0)."""
    text: str
    bbox: Tuple[float, float, float, float]  # (x0, y0, x1, y1) بالبكسل أو النقاط
    norm_bbox: Tuple[float, float, float, float]  # (nx0, ny0, nx1, ny1)
    source: str  # "native" أو "ocr"
    page_num: int
    confidence: float = 1.0

    @property
    def nx0(self) -> float:
        return self.norm_bbox[0]

    @property
    def ny0(self) -> float:
        return self.norm_bbox[1]

    @property
    def nx1(self) -> float:
        return self.norm_bbox[2]

    @property
    def ny1(self) -> float:
        return self.norm_bbox[3]

    @property
    def center_x(self) -> float:
        return (self.norm_bbox[0] + self.norm_bbox[2]) / 2.0

    @property
    def center_y(self) -> float:
        return (self.norm_bbox[1] + self.norm_bbox[3]) / 2.0


@dataclass
class PageData:
    """بيانات صفحة واحدة من البوليصة من مصدري Native و OCR."""
    page_num: int
    width: float
    height: float
    native_blocks: List[TextBlock] = field(default_factory=list)
    ocr_blocks: List[TextBlock] = field(default_factory=list)
    native_text: str = ""
    ocr_text: str = ""

    def get_preferred_blocks(self) -> List[TextBlock]:
        """يعيد كتل النص الأصلي إذا كانت كافية ومقروءة، وإلا يعيد كتل OCR."""
        clean_native = "".join(ch for ch in self.native_text if ch.isalnum())
        if len(clean_native) >= 60:
            return self.native_blocks
        return self.ocr_blocks if self.ocr_blocks else self.native_blocks


@dataclass
class DocumentData:
    """التمثيل الكامل للبوليصة متعددة الصفحات."""
    file_name: str
    file_path: str
    pages: List[PageData] = field(default_factory=list)

    @property
    def page_count(self) -> int:
        return len(self.pages)


@dataclass
class PatternClassification:
    """نتيجة تصنيف البوليصة إلى أحد الأنماط الستة."""
    file_name: str
    pattern_id: str
    pattern_name: str
    confidence: float
    matched_signals: List[str] = field(default_factory=list)
    scores_breakdown: Dict[str, float] = field(default_factory=dict)


@dataclass
class VehicleRecord:
    """سجل سيارة واحدة مع أدلة الربط المكاني والبنيوي والقيم الخام."""
    vehicle_name: str
    raw_vehicle_text: str
    year: Optional[str]
    vin: str
    raw_vin_text: str
    vin_valid_checksum: bool
    weight_kg: Optional[str]
    container_no: Optional[str]
    page_num: int
    evidence: str
    source: str
    # تقييم VIN بديل عن خانة التحقق الأمريكية (انظر lookups.assess_vin)
    vin_structure_valid: bool = True
    vin_brand: Optional[str] = None
    vin_year_code_year: Optional[int] = None
    vin_year_matches: Optional[bool] = None
    vin_brand_matches_name: Optional[bool] = None
    vin_ocr_corrected: bool = False


@dataclass
class ContainerRecord:
    """سجل حاوية واحدة."""
    container_no: str
    raw_text: str
    size_type: Optional[str] = None
    seal_no: Optional[str] = None
    packages: Optional[str] = None
    gross_weight_kg: Optional[str] = None
    measurement_cbm: Optional[str] = None
    page_num: int = 1
    tare_kg: Optional[str] = None
    iso6346_valid: Optional[bool] = None


@dataclass
class FieldCandidate:
    """قيمة حقل مستخرجة مع مصدرها وإحداثياتها للتحقق من التعارض."""
    value: str
    raw_value: str
    source: str  # "native" | "ocr" | "merged"
    page_num: int
    norm_bbox: Optional[Tuple[float, float, float, float]] = None


@dataclass
class ExtractionResult:
    """النتيجة النهائية الكاملة للبوليصة بعد الاستخراج والتحقق."""
    file_name: str
    pattern_id: str
    pattern_name: str
    pattern_confidence: float
    shipping_line: Optional[str] = None
    bl_number: Optional[str] = None
    shipment_date: Optional[str] = None
    shipper: Optional[str] = None
    consignee: Optional[str] = None
    notify_party: Optional[str] = None
    vessel: Optional[str] = None
    voyage: Optional[str] = None
    port_of_loading: Optional[str] = None
    port_of_discharge: Optional[str] = None
    final_destination: Optional[str] = None
    goods_description: Optional[str] = None
    total_packages: Optional[str] = None
    total_gross_weight_kg: Optional[str] = None
    hs_codes: List[str] = field(default_factory=list)
    containers: List[ContainerRecord] = field(default_factory=list)
    vehicles: List[VehicleRecord] = field(default_factory=list)
    raw_fields: Dict[str, List[FieldCandidate]] = field(default_factory=dict)
    validation: Dict[str, Any] = field(default_factory=dict)
    # قيم موحّدة: تواريخ ISO، أسماء الموانئ المعتمدة وUN/LOCODE
    normalized: Dict[str, Any] = field(default_factory=dict)
    # بوليصات متعددة الصفحات: ما أُعلن في الوثيقة مقابل ما وصلنا
    declared_pages: Optional[int] = None
    received_pages: Optional[int] = None
    declared_containers: Optional[int] = None
    doc_type: str = "bill_of_lading"  # أو release_instruction

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

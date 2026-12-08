"""關鍵字分類。名單改這裡，不改 CloudFilterResult 的欄位。"""

AD_KEYWORDS = (
    "促銷",
    "優惠",
    "折扣",
    "限時",
    "下殺",
    "免運",
    "特價",
    "廣告",
    "團購",
    "折價",
    "搶購",
    "立即選購",
    "滿額",
    "點我領",
    "限量",
    "回饋金",
)

IMPORTANT_KEYWORDS = (
    "會議",
    "開會",
    "合約",
    "報價",
    "交件",
    "截止",
    "請確認",
    "規格",
    "需求",
    "專案",
    "進度",
    "簽核",
    "附件",
    "工作",
    "文件",
    "討論",
    "議程",
    "交付",
)


def _hits(text: str, words: tuple[str, ...]) -> list[str]:
    return [word for word in words if word in text]


def classify(corpus: str) -> tuple[str, bool, list[str]]:
    """回傳 (label, index, reasons)。工作關鍵字不少於廣告關鍵字時留在 important。"""
    haystack = corpus.strip()
    ad_hits = _hits(haystack, AD_KEYWORDS)
    important_hits = _hits(haystack, IMPORTANT_KEYWORDS)
    reasons = [f"ad:{word}" for word in ad_hits]
    reasons.extend(f"important:{word}" for word in important_hits)
    if ad_hits and not important_hits:
        return "ad", False, reasons
    if important_hits and not ad_hits:
        return "important", True, reasons
    if ad_hits and important_hits:
        if len(important_hits) >= len(ad_hits):
            reasons.append("tie:important")
            return "important", True, reasons
        reasons.append("tie:ad")
        return "ad", False, reasons
    return "other", False, ["no_keyword"]

from django.db import models


class DocumentType(models.TextChoices):
    LICENSE = "LICENSE", "Driving licence"
    AADHAAR = "AADHAAR", "Aadhaar"
    PAN = "PAN", "PAN card"
    MEDICAL_CERTIFICATE = "MEDICAL_CERTIFICATE", "Medical certificate"
    PHOTO = "PHOTO", "Photograph"
    RC = "RC", "Registration certificate"
    INSURANCE = "INSURANCE", "Insurance"
    FITNESS = "FITNESS", "Fitness certificate"
    PERMIT = "PERMIT", "Permit"
    POLLUTION = "POLLUTION", "Pollution certificate"
    ROAD_TAX = "ROAD_TAX", "Road tax"
    CONSIGNMENT_NOTE = "CONSIGNMENT_NOTE", "Consignment note / LR"
    EWAY_BILL = "EWAY_BILL", "E-way bill"
    DELIVERY_PROOF = "DELIVERY_PROOF", "Proof of delivery"
    OTHER = "OTHER", "Other"


DRIVER_DOCUMENT_TYPES = {
    DocumentType.LICENSE, DocumentType.AADHAAR, DocumentType.PAN,
    DocumentType.MEDICAL_CERTIFICATE, DocumentType.PHOTO, DocumentType.OTHER,
}
VEHICLE_DOCUMENT_TYPES = {
    DocumentType.RC, DocumentType.INSURANCE, DocumentType.FITNESS, DocumentType.PERMIT,
    DocumentType.POLLUTION, DocumentType.ROAD_TAX, DocumentType.OTHER,
}
TRIP_DOCUMENT_TYPES = {
    DocumentType.CONSIGNMENT_NOTE, DocumentType.EWAY_BILL, DocumentType.DELIVERY_PROOF,
    DocumentType.OTHER,
}

from typing import Any

from pydantic import BaseModel, Field


class PredictRequest(BaseModel):
    features: dict[str, float | str] = Field(
        ..., description="feature name -> value. Numbers for numeric inputs; for categorical inputs the label (e.g. \"Fall\") or its numeric code.")
    explain: bool = Field(False, description="include per-feature SHAP contributions")


class BatchPredictRequest(BaseModel):
    rows: list[dict[str, float | str]] = Field(..., min_length=1)


class PredictResponse(BaseModel):
    model: str
    model_version: str
    task: str
    result: dict[str, Any]
    inference_ms: float
    warnings: list[str] = []


class BatchPredictResponse(BaseModel):
    model: str
    model_version: str
    task: str
    results: list[dict[str, Any]]
    inference_ms: float

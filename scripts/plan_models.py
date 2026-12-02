
from datetime import date
from pydantic import BaseModel, ValidationError, Field

class PlanInput(BaseModel):
    city: str = Field(min_length=2, max_length=50)
    country: str = Field(min_length=2, max_length=50)
    dates: list[date] = Field(min_length=1, max_length=5)
    start_lat: float = Field(ge=-90, le=90)
    start_lon: float = Field(ge=-180, le=180)
    pace: str = Field(pattern="(relaxed|moderate|intensive)")
    topics: list[str] = Field(min_length=1)


class PlanInputError(ValueError):
    """Structured validation error for a plan request."""

    def __init__(self, errors: list[dict]):
        self.errors = errors
        super().__init__("Invalid plan input")

    def as_dict(self) -> dict:
        return {"status": "invalid_request", "errors": self.errors}


def validate_plan_input(data: dict) -> PlanInput:
    """Validate a raw request before any database or routing work."""
    try:
        return PlanInput.model_validate(data)
    except ValidationError as exc:
        errors = []
        for error in exc.errors():
            field = ".".join(str(part) for part in error["loc"]) or "request"
            errors.append(
                {
                    "field": field,
                    "message": error["msg"],
                    "type": error["type"],
                }
            )
        raise PlanInputError(errors) from exc


if __name__ == "__main__":
  user_input = { "city": "Boston" }
  try:
    PlanInput(city="Boston", country="US", dates=[date(2024, 10, 15)], start_lat=0, start_lon=0, pace="relaxed", topics=[])
  except ValidationError as e:
    print(e)
  


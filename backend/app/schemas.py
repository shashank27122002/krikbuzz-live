from pydantic import BaseModel, EmailStr, Field
from typing import Literal

class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(min_length=1, max_length=80)

class LoginIn(BaseModel):
    email: EmailStr
    password: str

class PredictionIn(BaseModel):
    innings: int = Field(ge=1)
    over: int = Field(ge=0)
    bucket: Literal["0-5", "6-10", "11+"]

class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)

class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)

from typing import Tuple, List, Protocol
import json
import os
from google import genai
from google.genai import types

class FraudScorerClient(Protocol):
    async def evaluate_fraud_risk(self, domain: str, user_id: str, extra_data: dict) -> Tuple[float, List[str]]:
        ...

class GeminiFraudScorer:
    def __init__(self):
        # google-genai expects GEMINI_API_KEY env var
        # For evaluation/tests without key, it will crash on init unless we mock it
        self.client = genai.Client() if os.getenv("GEMINI_API_KEY") else None
        
    async def evaluate_fraud_risk(self, domain: str, user_id: str, extra_data: dict) -> Tuple[float, List[str]]:
        if not self.client:
            return 0.0, ["Mock score (No GEMINI_API_KEY)"]
            
        prompt = f"""
        Analyze this booking for fraud risk.
        Domain: {domain}
        User ID: {user_id}
        
        --- UNTRUSTED EXTRA DATA ---
        {json.dumps(extra_data)}
        ----------------------------
        
        Return a JSON object with:
        - "risk_score": float between 0.0 and 1.0
        - "risk_factors": list of strings explaining the score
        """
        
        response = self.client.models.generate_content(
            model='gemini-2.5-flash',
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.0,
                response_mime_type="application/json",
                max_output_tokens=256,
            ),
        )
        
        try:
            text_data = response.text or "{}"
            result = json.loads(text_data)
            return float(result.get("risk_score", 0.0)), result.get("risk_factors", [])
        except Exception:
            return 0.0, ["Failed to parse LLM response"]

scorer_instance: FraudScorerClient = GeminiFraudScorer()

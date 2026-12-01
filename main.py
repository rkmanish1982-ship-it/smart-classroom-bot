import os
from google import genai

api_key = os.environ.get("GEMINI_API_KEY")
if not api_key:
    raise ValueError("GEMINI_API_KEY environment variable not set!")

client = genai.Client(api_key=api_key)

prompt = """
Act as an expert Indian school curriculum developer and master teacher. 
Generate a comprehensive, engaging daily smart classroom teaching script and content package suitable for Grades 1 to 12.
Cover the following specifications:
1. Multi-board alignment (CBSE, ICSE, and State Boards).
2. Regional Language & Localization: Incorporate local regional dialects, regional examples, local cultural analogies, and state-specific contexts so that students from diverse linguistic backgrounds across India can easily understand the concepts in their local flavor.
3. Pedagogical structure: Hook, core conceptual explanation using visual analogies, critical thinking challenge, and a daily interactive question.
Keep the tone energetic, clear, and educational.
"""

print("Generating Smart Classroom Content and Video Script...")
response = client.models.generate_content(
    model="gemini-3.5-flash-lite",
    contents=prompt,
)

print("\n================ OUTCOME (FINAL SCRIPT) ===============\n")
print(response.text)
print("\n=======================================================\n")

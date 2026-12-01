import os
import google.generativeai as genai

# 1. Retrieve API Key securely from GitHub Secrets
api_key = os.environ.get("GEMINI_API_KEY")
if not api_key:
    raise ValueError("GEMINI_API_KEY environment variable not set!")

genai.configure(api_key=api_key)

# 2. Use the stable and powerful model
model = genai.GenerativeModel('gemini-1.5-pro')

# 3. Final Smart Classroom Script Generation Prompt (Including Regional Languages & Localization)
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
response = model.generate_content(prompt)

print("\n================ OUTCOME (FINAL SCRIPT) ===============\n")
print(response.text)
print("\n=======================================================\n")

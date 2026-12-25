from dotenv import load_dotenv

load_dotenv()

from app.llm import analyze_message


test_messages = [
    "Kal shaam ko deliver kar dena",
    "Deliver day after tomorrow morning",
    "I don't have cash. Can I pay online?",
    "Haan sahi hai"
]


for message in test_messages:

    result = analyze_message(message)

    print("\nInput:", message)
    print(result.model_dump_json(indent=2))
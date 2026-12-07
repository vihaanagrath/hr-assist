"""Retrieval test: needs no Claude key. Is the right policy section in the top 3 results?

Run:  python tests/test_retrieval.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from hr_assist import config
from hr_assist.retrieve import Retriever

# (question, chunk ids of which at least one must be in the top 3)
CASES = [
    ("How many casual leave days do employees receive?", ["02-3", "02-2", "01-4"]),
    ("Do I need a medical certificate for sick leave?", ["02-4"]),
    ("Can I carry forward my earned leave to next year?", ["02-5"]),
    ("How long is maternity leave?", ["02-6"]),
    ("How many days of paternity leave do I get?", ["02-6"]),
    ("If I take leave on Friday and Monday, do Saturday and Sunday count as leave?", ["02-10"]),
    ("Is Diwali a holiday in 2027?", ["02-AnnexureA"]),
    ("What happens if I come late to office four times in a month?", ["03-4"]),
    ("I forgot to swipe my card yesterday, how do I fix my attendance?", ["03-5"]),
    ("How do I claim comp-off for working on a Sunday?", ["03-8"]),
    ("What is the night shift allowance?", ["03-6"]),
    ("How many days a week can I work from home?", ["04-2", "01-4"]),
    ("Can I work from outside India for two weeks?", ["04-5"]),
    ("Is there an allowance to buy a chair for my home office?", ["04-7", "05-8"]),
    ("How much can I claim for my home broadband bill?", ["05-6"]),
    ("What is the hotel limit for a Band A employee travelling to Mumbai?", ["05-4"]),
    ("By when must I submit an expense claim?", ["05-2"]),
    ("Are my parents covered under the company health insurance?", ["06-4"]),
    ("How do I make a cashless hospitalisation claim?", ["06-5"]),
    ("When is salary credited every month?", ["07-1"]),
    ("When do I have to submit investment proofs for tax?", ["07-5"]),
    ("Can I accept a gift from a vendor?", ["08-5"]),
    ("Am I allowed to do freelance work on weekends?", ["08-4"]),
    ("How do I raise a grievance against my manager?", ["09-4"]),
    ("What is the time limit to file a sexual harassment complaint?", ["10-5"]),
    ("How long is the probation period?", ["11-6"]),
    ("What documents do I need to bring on my joining day?", ["11-4"]),
    ("How much is the employee referral bonus?", ["11-8"]),
    ("What is the notice period if I resign?", ["12-3"]),
    ("Can I buy out my notice period?", ["12-4"]),
    ("When will I get my full and final settlement?", ["12-7"]),
    ("Will my unused earned leave be paid when I leave?", ["12-7", "02-5"]),
]

# Questions the knowledge base cannot answer: shown to judge the confidence threshold.
OFF_TOPIC = [
    "What is the capital of France?", "Write me a Python script to sort a list",
    "Who won the cricket world cup?", "Does the company offer stock options or ESOPs?",
    "Can I take a one year sabbatical for higher studies?", "Recommend a good restaurant in Pune",
    "What is the weather today?", "Tell me a joke",
]


def main():
    r = Retriever()
    hit1 = hit3 = 0
    sims = []
    for q, expected in CASES:
        res = r.search(q)
        ids = [h.chunk.chunk_id for h in res.hits]
        ok1, ok3 = ids[0] in expected, any(i in expected for i in ids[:3])
        hit1 += ok1
        hit3 += ok3
        sims.append(res.top_similarity)
        if not ok3:
            print(f"MISS  {q}\n      expected {expected}, got {ids[:3]}")
    n = len(CASES)
    print(f"\nIn-scope questions: {n} | right section ranked 1st: {hit1}/{n} | in top 3: {hit3}/{n}")
    print(f"In-scope best similarity: min {min(sims):.2f}, average {sum(sims)/n:.2f}")
    print(f"\nOff-topic questions (threshold {config.MIN_DENSE_SIM}):")
    for q in OFF_TOPIC:
        res = r.search(q)
        print(f"  {res.top_similarity:.2f}  {'answerable' if res.confident else 'no reliable source'}  | {q}")
    return 0 if hit3 == n else 1


if __name__ == "__main__":
    sys.exit(main())

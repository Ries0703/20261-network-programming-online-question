import ipaddress
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def variant(topic, rng):
    """Parameterised textbook exercises; no application data is embedded in the GUI."""
    kind = rng.randrange(4)
    n = rng.randrange(5, 500)
    if topic == 1:
        if kind == 0:
            prefix = rng.randrange(20, 30)
            net = ipaddress.ip_network(
                f"10.{rng.randrange(256)}.{rng.randrange(256)}.0/{prefix}", strict=False
            )
            correct = net.num_addresses - 2
            return (
                f"How many usable host addresses does {net} have in a conventional IPv4 subnet?",
                str(correct),
                [str(correct + 2), str(correct + 1), str(correct // 2)],
                f"There are 2^(32-{prefix}) addresses; reserve the network and broadcast addresses, leaving {correct}.",
            )
        if kind == 1:
            received = rng.randrange(1, n)
            return (
                f"A TCP frame contains {n} bytes. The first recv() returns {received} bytes. How many frame bytes remain?",
                str(n - received),
                [str(n), str(n + received), str(n - received + 1)],
                f"TCP is a byte stream: the application must still read {n} - {received} = {n - received} bytes.",
            )
        if kind == 2:
            sent = rng.randrange(1, n)
            return (
                f"send() accepts {sent} bytes from a {n}-byte buffer. What offset should the next send() use?",
                str(sent),
                [str(n), str(n + sent), "0"],
                f"Advance by the {sent} bytes successfully sent, then send the remaining {n - sent} bytes.",
            )
        bits = rng.randrange(4, 15)
        return (
            f"An IPv4 subnet has {bits} host bits. What is its prefix length?",
            str(32 - bits),
            [str(bits), str(31 - bits), str(33 - bits)],
            f"IPv4 has 32 bits, so the prefix is 32 - {bits} = {32 - bits}.",
        )
    if topic == 2:
        if kind == 0:
            width = rng.choice([2, 4, 8])
            return (
                f"On a platform where sizeof(int) is {width}, how many bytes does int values[{n}] occupy?",
                str(n * width),
                [str(n), str(n + width), str(n * width + width)],
                f"An array has {n} elements of {width} bytes each: {n * width} bytes.",
            )
        if kind == 1:
            return (
                f"A C string has {n} visible ASCII characters. What is the minimum buffer size including the terminator?",
                str(n + 1),
                [str(n), str(n + 2), str(2 * n)],
                f"Allocate {n} character bytes plus one null terminator: {n + 1} bytes.",
            )
        if kind == 2:
            divisor = rng.randrange(2, 10)
            return (
                f"What is the result of the C integer expression {n} % {divisor}?",
                str(n % divisor),
                [
                    str(n % divisor + divisor),
                    str(n % divisor + 2 * divisor),
                    str(n % divisor + 3 * divisor),
                ],
                f"The % operator gives the remainder; {n} = {n // divisor} * {divisor} + {n % divisor}.",
            )
        start = rng.randrange(1, 20)
        return (
            f"How many iterations run in for (int i = {start}; i < {start + n}; ++i)?",
            str(n),
            [str(n - 1), str(n + 1), str(start + n)],
            f"The upper bound is exclusive, so the loop runs {start + n} - {start} = {n} times.",
        )
    if kind == 0:
        page = rng.choice([1024, 4096, 8192])
        size = n * page + rng.randrange(1, page)
        return (
            f"With {page}-byte pages, how many pages are needed to store {size} bytes?",
            str(n + 1),
            [str(n), str(n + 2), str(n + 3)],
            f"Round {size}/{page} upward: {n + 1} pages are needed.",
        )
    if kind == 1:
        threads = rng.randrange(2, 10)
        return (
            f"{threads} threads each increment a mutex-protected counter {n} times, starting at zero. What is the final value?",
            str(threads * n),
            [str(n), str(threads + n), str(threads * n + 1)],
            f"The mutex prevents lost updates, so {threads} * {n} = {threads * n}.",
        )
    if kind == 2:
        total = rng.randrange(2, 10)
        return (
            f"{total} CPU tasks each need {n} ms with no idle time or switching cost. What is total CPU work in ms?",
            str(total * n),
            [str(n), str(total + n), str(total * n + total)],
            f"Total work is the sum of all {total} tasks: {total * n} ms.",
        )
    quantum = rng.randrange(2, 20)
    return (
        f"A CPU-bound task needs {n} ms. With round-robin quantum {quantum} ms, how many time slices are required?",
        str((n + quantum - 1) // quantum),
        [
            str((n + quantum - 1) // quantum + 1),
            str((n + quantum - 1) // quantum + 2),
            str((n + quantum - 1) // quantum + 3),
        ],
        f"Round the division upward: ceil({n}/{quantum}) = {(n + quantum - 1) // quantum}.",
    )


def question_rows(count, seed):
    rng = random.Random(seed)
    bank = json.loads((ROOT / "tools/demo_bank.json").read_text(encoding="utf-8"))
    used = set()
    for index in range(count):
        topic = index % 3 + 1
        if index < 24 and index % 2 == 0:
            item = bank[(topic - 1) * 8 + index // 3]
            prompt, correct = item["prompt"], item["choices"][item["correct_choice"]]
            distractors = [v for k, v in item["choices"].items() if k != item["correct_choice"]]
            explanation = item["explanation"]
        else:
            while True:
                prompt, correct, distractors, explanation = variant(topic, rng)
                if prompt not in used and len(set([correct] + distractors)) == 4:
                    break
        used.add(prompt)
        options = [correct] + distractors
        rng.shuffle(options)
        yield (
            topic,
            ("EASY", "MEDIUM", "HARD")[(index // 3) % 3],
            prompt,
            json.dumps(dict(zip("ABCD", options))),
            "ABCD"[options.index(correct)],
            explanation,
        )

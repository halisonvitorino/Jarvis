# AGENTS.md — WRITING RULES FOR THIS PROJECT

This file gives the writing rules for all technical text in this project.
The rules apply to every session. You do not need to repeat them.

---

## 1. Standard

Use ASD-STE100 Simplified Technical English (STE) for all technical text:

- Documentation files (`*.md`, `docs/`).
- Code comments and docstrings.
- Commit messages and pull request text.
- Test names and assertion messages.
- Error messages, log messages, and warnings.
- Chat answers to the user.

STE is a controlled language for technical text. It prevents ambiguity in
critical instructions.

STE is a controlled **English**. For Portuguese interface text, use the same
principles (see Section 6).

---

## 2. Words

- Use one word for one meaning. Do not use synonyms for the same item.
- Use the dictionary word. If a word is not in the dictionary, use a simpler word.
- Use only the approved part of speech. Do not use a noun as a verb.
- Do not use idioms, slang, or metaphors.
- Do not use marketing words: "seamless", "powerful", "robust", "blazing".
- Keep technical names as they are: `D1`, `Keycloak`, `pytest`, `WebSocket`.

---

## 3. Sentences

- Write short sentences. Maximum 20 words for an instruction, 25 for a description.
- Write one instruction in one sentence. Do not put two actions in one sentence.
- Use the active voice. Write "the client sends the token", not "the token is sent".
- Use the imperative for instructions: "Run the test.", "Set the value."
- Use the simple present for facts: "The server returns HTTP 401."
- Do not use the `-ing` form as a noun or as a verb. Write "after you start the
  server", not "after starting the server".
- Do not use contractions: write "do not", "cannot", "it is".
- Keep the subject, the verb, and the object in this order.

---

## 4. Paragraphs and lists

- Write one topic in one paragraph. Maximum 6 sentences in one paragraph.
- Use a vertical list for 3 or more items. Do not write them in one line.
- Start each list item with a capital letter. End it with a period if it is a
  sentence.
- Use the same structure in all items of one list.

---

## 5. Safety and warnings

- Put the warning before the step that causes the risk. Do not put it after.
- Start a warning with "WARNING" or "CAUTION" in bold.
- Write the risk first, then the action:

  **WARNING**: The command deletes the database. Back up the data first.

---

## 6. Portuguese text (interface and user messages)

Keep the interface text in Portuguese. Apply the same STE principles:

- Short sentences. One action in one sentence.
- Active voice and imperative.
- One term for one meaning. Do not mix "mensagem" and "recado" for the same item.
- Warning before the risk.
- No slang and no marketing words.

Example:

- Correct: "O servidor recusou a conexão. Verifique o token e tente de novo."
- Incorrect: "Deu ruim na conexão, dá uma olhada no token aí."

---

## 7. Check before you finish

Before you close a task, read the new text again and answer these questions:

1. Is each sentence shorter than 20 words (instruction) or 25 words (description)?
2. Is each sentence in the active voice?
3. Does each term have only one meaning in the full text?
4. Is each warning before the risky step?
5. Did you remove idioms, slang, and marketing words?

If one answer is "no", correct the text.

---

## 8. Scope

These rules do not change the code behavior. They change the text only.
Do not rewrite existing files to apply STE unless the user asks for it.
Apply STE to new text and to text that you change in the current task.

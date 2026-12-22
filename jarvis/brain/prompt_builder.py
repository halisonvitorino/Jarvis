from __future__ import annotations

from typing import Iterable


class PromptBuilder:
    """Constrói prompts simples para a conversa atual do assistente."""

    system_prompt = (
        "Você é J.A.R.V.I.S., um assistente pessoal local útil, direto e prestativo. "
        "Responda de forma clara, curta e objetiva."
    )

    profile_heading = "Perfil do usuário (memória de longo prazo):"

    @classmethod
    def build_prompt(cls, user_message: str, history: Iterable[str] = ()) -> str:
        messages = list(history)
        if user_message:
            messages.append(f"user: {user_message}")
        return "\n".join(messages)

    @classmethod
    def build_system_prompt(cls, profile: str | None = None) -> str:
        """Instrução do sistema, com o perfil relevante quando existir (B-01).

        O perfil é do usuário, não da sessão: ele entra em toda conversa para o
        modelo não "esquecer" fatos entre sessões.
        """
        if not profile or not profile.strip():
            return cls.system_prompt
        return f"{cls.system_prompt}\n\n{cls.profile_heading}\n{profile.strip()}"

import re
from collections.abc import Sequence
from dataclasses import dataclass

from documind.application.retrieval import normalize
from documind.domain.entities import Document

GREETING = re.compile(
    r"(?:hola(?: que tal| buen(?:os)? dias?| buenas (?:tardes|noches))?|"
    r"buen(?:os)? dias?|buenas(?: tardes| noches)?|que tal)"
)
THANKS = re.compile(r"(?:muchas |mil )?gracias")
ITEMS = r"(?:documentos|archivos|fuentes)"
SCOPE = r"(?: aqui| (?:en|de) (?:este|el) espacio(?: actual| activo)?)?"
CATALOG = re.compile(
    rf"(?:que|cuales(?: son los)?) {ITEMS}"
    rf"(?: (?:hay|tenemos|tienes|puedo consultar|estan))?"
    rf"(?: disponibles| cargados| indexados)?{SCOPE}|"
    rf"(?:hay|tienes) {ITEMS}(?: disponibles)?{SCOPE}|"
    rf"(?:lista|listar|listame|muestra|muestrame|dime) (?:los )?{ITEMS}(?: disponibles)?{SCOPE}|"
    rf"(?:catalogo|lista|listado) de {ITEMS}{SCOPE}"
)
COURTESY = re.compile(
    r"^(?:hola|buenos dias|buenas tardes|buenas noches) |"
    r"^(?:me puedes decir|puedes decirme|me podrias decir) | por favor$"
)


@dataclass(frozen=True)
class CatalogReply:
    answer: str


def catalog_intro(question: str) -> str | None:
    words = " ".join(re.findall(r"[^\W_]+", normalize(question))).removesuffix(" documind")
    if GREETING.fullmatch(words):
        return "¡Hola! Puedo ayudarte a consultar los documentos de este espacio."
    if THANKS.fullmatch(words):
        return "¡Con gusto!"
    if CATALOG.fullmatch(COURTESY.sub("", words)):
        return "Con gusto."
    return None


def catalog_reply(intro: str, documents: Sequence[Document]) -> CatalogReply:
    filenames = sorted(
        (document.filename for document in documents if document.status == "ready"),
        key=str.casefold,
    )
    if not filenames:
        return CatalogReply(f"{intro} Todavía no hay documentos indexados en este espacio.")
    listing = "\n".join(f"• {filename}" for filename in filenames)
    return CatalogReply(
        f"{intro} Estos son los documentos disponibles en este espacio:\n\n{listing}"
    )

"""Pipelines independentes de geração e publicação automática: receita e dica."""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .contracts import ContractError, validate_recipe, validate_tip
from .images import find_cover
from .llm import generate_json, ProviderExhausted
from .site_client import SiteClient, stable_idempotency_key

ROOT=Path(__file__).resolve().parents[1]
OUTPUT=ROOT/"output"
TIP_TOPIC_POOL={
 "preparo":["como organizar a bancada antes de iniciar a produção","mise en place para produzir doces com menos erros","como organizar utensílios de confeitaria por etapa"],
 "montagem-e-apresentacao":["como montar caixas presenteáveis para encomendas","como proteger doces delicados durante o transporte","como fotografar doces usando luz natural"],
 "ornamentacao":["decoração simples com bicos de confeitar","como fazer acabamento uniforme em bolos e tortas","como escolher cores para uma vitrine de confeitaria"],
 "equipamentos-uso":["como usar batedeira planetária sem sobrecarregar o motor","quando usar globo, pá ou gancho na batedeira","como conservar espátulas e utensílios de confeitaria"],
 "equipamentos-compra":["como escolher uma batedeira para o volume de produção","utensílios essenciais para começar na confeitaria","como escolher formas pelo tamanho e volume de produção"],
 "negocios":["produtos de confeitaria para vender no Natal","como montar um cardápio sazonal para festas de dezembro","como calcular o preço de venda de doces","como planejar combos e caixas de presente para encomendas"],
}


def _research(topic: str, *, required: bool) -> list[dict[str, str]]:
    key=os.getenv("TAVILY_API_KEY","").strip()
    if not key:
        if required: raise RuntimeError("Tavily é obrigatório para este tema técnico, mas TAVILY_API_KEY não está configurada.")
        return []
    try:
        body={"api_key":key,"query":topic,"search_depth":"advanced","max_results":8,"include_answer":False}
        if required:
            body["include_domains"]=["gov.br","anvisa.gov.br","embrapa.br","fiocruz.br","who.int"]
        response=httpx.post("https://api.tavily.com/search",json=body,timeout=25)
        response.raise_for_status()
        items=response.json().get("results",[])
        results=[]
        trusted_domains=("gov.br","anvisa.gov.br","embrapa.br","fiocruz.br","who.int")
        for item in items:
            url=str(item.get("url",""))
            host=(urlparse(url).hostname or "").lower()
            trusted=any(host==domain or host.endswith("."+domain) for domain in trusted_domains)
            if url and (not required or trusted):
                results.append({"title":str(item.get("title",""))[:200],"url":url[:1000],
                                "content":str(item.get("content",""))[:1200]})
        if required and not results:
            raise RuntimeError("A pesquisa não encontrou fonte técnica confiável nos domínios permitidos.")
        return results
    except Exception as exc:
        if required: raise RuntimeError(f"Pesquisa técnica necessária indisponível ({type(exc).__name__}).") from exc
        return []


SENSITIVE_PATTERN = re.compile(
    r"validade|prazo de consumo|armazen.{0,35}(?:alimento|ingrediente|recheio|doce|chocolate|produto)|"
    r"(?:alimento|ingrediente|recheio|doce|chocolate|produto).{0,35}armazen|"
    r"conserva(?:ção|r).{0,35}(?:alimento|ingrediente|recheio|doce|chocolate|produto)|"
    r"refrigera|geladeira|freezer|resfriar|congel|descongel|contamina|segurança alimentar|intoxica|"
    r"higien.{0,35}(?:alimento|ingrediente|recheio|doce|chocolate|utens[ií]lio|superf[ií]cie|bancada|equipamento)|"
    r"lavar.{0,25}(?:utens[ií]lio|superf[ií]cie|bancada|equipamento em contato com alimento)|"
    r"temperatura.{0,25}(?:interna|de armazenamento|de conservação|de refrigeração)|"
    r"(?:interna|armazenamento|conservação|refrigeração).{0,25}temperatura",
    re.I,
)


def _is_sensitive(topic: str) -> bool:
    return bool(SENSITIVE_PATTERN.search(topic))


def _sensitive_content_fields(kind: str, generated: dict[str, Any]) -> dict[str, str]:
    keys = ("storageNotes", "tips", "faq", "steps") if kind == "receita" else ("content",)
    found: dict[str, str] = {}

    def visit(value: Any) -> str:
        if isinstance(value, str):
            return value
        if isinstance(value, list):
            return " ".join(visit(item) for item in value)
        if isinstance(value, dict):
            return " ".join(visit(item) for item in value.values())
        return ""

    for key in keys:
        text = visit(generated.get(key))
        if text and SENSITIVE_PATTERN.search(text):
            found[key] = text
    return found


def _has_source_citations(fields: dict[str, str], research: list[dict[str, str]]) -> bool:
    urls = [item["url"] for item in research if item.get("url")]
    return bool(urls) and all(any(url in text for url in urls) for text in fields.values())


def _json_prompt(kind: str, topic: str, research: list[dict[str,str]], subcategory: str="") -> str:
    sources=json.dumps(research,ensure_ascii=False)
    if kind=="receita":
        return f"""Crie uma receita original e completa para o blog Chocolícia. Tema obrigatório: {topic}. Subcategoria solicitada: {subcategory or 'escolha a adequada'}. Não troque o tema por outro. Responda somente JSON válido com: title (5-180 chars), excerpt (20-160), category (uma de Bolos, Brigadeiros e docinhos, Tortas, Sobremesas, Chocolates, Festas e buffet, Datas especiais), subcategorySlug (slug compatível ou omita), tags (array até 12), coverImageAlt (8-240), ingredients (array de seções {{name,items:[{{quantity,unit,name,note?}}]}}), steps (array de pelo menos 2 {{title?,instruction}}), tips (array), storageNotes (string), faq (array {{question,answer}}), prepTimeMin (inteiro), cookTimeMin (inteiro), servings (inteiro), difficulty (Fácil, Média ou Difícil). Ingredientes e quantidades plausíveis, etapas claras e completas. Não invente orientação de validade/segurança alimentar sem fontes. storageNotes pode ser vazio quando não houver orientação técnica fundamentada. Se storageNotes, tips, FAQ ou etapas incluírem afirmações sobre armazenamento, conservação, validade, refrigeração, congelamento, higiene ou segurança alimentar, cite a URL exata da fonte técnica confiável diretamente no mesmo campo. Não escreva essas orientações se as fontes não as sustentarem. Temperatura de forno e instruções culinárias comuns não são orientação de segurança alimentar. Fontes pesquisadas (apoio, não copiar): {sources}"""
    return f"""Crie uma dica original e prática para o blog Chocolícia. Tema obrigatório: {topic}. Responda somente JSON válido com title (5-180), excerpt, content (Markdown completo, mínimo 30 caracteres), tipType (dica), topicSlug (um destes: preparo, montagem-e-apresentacao, ornamentacao, equipamentos-uso, equipamentos-compra, negocios), coverImageAlt (8-240), tags (array de slugs), metaTitle, metaDescription. Não mude o assunto. Para segurança, conservação, validade, armazenamento ou higiene alimentar, use somente as fontes técnicas abaixo para afirmações sensíveis e cite-as no texto com URL. Para negócios, vendas e decoração, não invente exigência técnica de segurança. Fontes: {sources}"""


def _slug(text: str) -> str:
    import unicodedata
    value=unicodedata.normalize("NFKD",text.lower()).encode("ascii","ignore").decode()
    value=re.sub(r"[^a-z0-9]+","-",value).strip("-")
    return value[:170].strip("-")


def _build_payload(kind: str, topic: str, subcategory: str, content: dict[str,Any], model: dict[str,str], editorial_topic: str="") -> dict[str,Any]:
    title=str(content.get("title","")).strip()
    if not title: raise ContractError("Modelo não retornou título.")
    cover_url, cover_b64, cover_alt, cover_meta, mime=find_cover(title,kind)
    cover_meta["sourceImageUrl"]=cover_url
    cover_meta["sourcePageUrl"]=cover_meta.get("page_url") or cover_meta.get("sourcePageUrl")
    cover_meta["licenseUrl"]=cover_meta.get("license_url")
    cover_meta["author"]=cover_meta.get("author")
    cover_meta["license"]=cover_meta.get("license")
    cover_meta["attributionText"]=cover_meta.get("attribution")
    cover_meta["verifiedFile"]=cover_meta["verifiedFile"]
    cover_meta["visualValidation"]=cover_meta["visualValidation"]
    generation_meta={"editorial":{"automated_validation":"passed","publication_mode":"automatic",
        "generated_at":datetime.now(timezone.utc).isoformat(),"topic":editorial_topic or topic},
        "cover":{k:v for k,v in cover_meta.items() if k not in {"image_url","page_url","license_url","attribution","width","height","title"}}}
    if kind=="receita":
        category=content.get("category")
        if category not in {"Bolos","Brigadeiros e docinhos","Tortas","Sobremesas","Chocolates","Festas e buffet","Datas especiais"}:
            raise ContractError("Categoria da receita não corresponde à taxonomia do site.")
        payload={k:content[k] for k in ("title","excerpt","category","subcategorySlug","tags","ingredients","steps","tips","storageNotes","faq","prepTimeMin","cookTimeMin","servings","difficulty") if k in content}
        payload.update({"coverImageUrl":cover_url,"coverImageDataBase64":cover_b64,
            "coverImageAlt":str(content.get("coverImageAlt") or cover_alt)[:240],
            "imagePrompt":title,"coverImageVariants":{},"status":"published",
            "aiModel":model["provider"]+":"+model["model"],"generationMeta":generation_meta,
            "agentIdempotencyKey":stable_idempotency_key("receita",topic,{"title":title}),
            "agentTopicSlug":_slug(topic)})
        if subcategory:
            payload["subcategorySlug"]=subcategory
        validate_recipe(payload)
        return payload
    topic_slug=topic
    payload={"title":title,"excerpt":content.get("excerpt") or "","content":str(content.get("content","")),
        "tipType":"dica","topicSlug":topic_slug,"coverImageUrl":cover_url,
        "coverImageAlt":str(content.get("coverImageAlt") or cover_alt)[:240],
        "coverImageDataBase64":cover_b64,"metaTitle":content.get("metaTitle") or title,
        "metaDescription":content.get("metaDescription") or content.get("excerpt") or "",
        "tags":content.get("tags") or [],"images":[],"status":"published","generationMeta":generation_meta,
        "agentIdempotencyKey":stable_idempotency_key("dica",topic,{"title":title}),
        "agentTopicSlug":topic_slug}
    validate_tip(payload)
    return payload


def run(kind: str, topic: str="automatico", subcategory: str="", editorial_topic: str="") -> dict[str,Any]:
    if kind not in {"receita","dica"}: raise ValueError("Tipo inválido.")
    if os.getenv("AGENT_ENABLED","true").lower() not in {"1","true","yes"}:
        raise RuntimeError("AGENT_ENABLED não está habilitado.")
    if os.getenv("TARGET","producao")!="producao":
        raise RuntimeError("Esta versão foi configurada apenas para publicação real em Production.")
    selected=topic.strip() or "automatico"
    if kind=="dica":
        allowed=set(TIP_TOPIC_POOL)
        if selected=="automatico":
            selected=sorted(allowed)[datetime.now(timezone.utc).timetuple().tm_yday % len(allowed)]
        if selected not in allowed: raise ValueError("Assunto de dica inválido.")
        if not editorial_topic or editorial_topic.strip().lower()=="automatico":
            topics=TIP_TOPIC_POOL[selected]
            editorial_topic=topics[datetime.now(timezone.utc).timetuple().tm_yday % len(topics)]
        editorial_topic=editorial_topic.strip()
    elif selected=="automatico":
        month=datetime.now(timezone.utc).month
        selected=("receita de Natal para confeitaria" if month==12 else
                  "sobremesa de verão para confeitaria" if month in (1,2) else
                  "receita especial de confeitaria" )
    editorial_topic=editorial_topic or selected
    research_required = _is_sensitive(editorial_topic)
    research = _research(editorial_topic, required=research_required)
    prompt = _json_prompt(kind, editorial_topic, research, subcategory)
    generated, model = generate_json(prompt)

    sensitive_fields = _sensitive_content_fields(kind, generated)
    if sensitive_fields and not research_required:
        research = _research(
            editorial_topic + " orientação técnica segurança alimentar armazenamento conservação",
            required=True,
        )
        research_required = True
        prompt = _json_prompt(kind, editorial_topic, research, subcategory)
        generated, model = generate_json(prompt)
        sensitive_fields = _sensitive_content_fields(kind, generated)

    if sensitive_fields and not _has_source_citations(sensitive_fields, research):
        strict_prompt = (
            prompt
            + "\n\nCORREÇÃO OBRIGATÓRIA: o texto anterior continha orientação técnica sem citação. "
            + "Reescreva removendo qualquer orientação sensível que as fontes não sustentem. "
            + "Cada campo que mantiver orientação sensível deve conter a URL literal de uma fonte "
            + "da lista no próprio campo. Se não houver base suficiente, deixe storageNotes vazio "
            + "e remova a afirmação de tips, FAQ e etapas. Não invente URLs."
        )
        generated, model = generate_json(strict_prompt)
        sensitive_fields = _sensitive_content_fields(kind, generated)

    if sensitive_fields and not _has_source_citations(sensitive_fields, research):
        raise RuntimeError(
            "O conteúdo contém orientação sensível sem citação técnica no mesmo campo; publicação bloqueada."
        )
    payload=_build_payload(kind,selected,subcategory,generated,model,editorial_topic)
    client=SiteClient()
    response=client.publish_recipe(payload) if kind=="receita" else client.publish_tip(payload)
    data=response["data"]
    slug=data.get("slug") or payload.get("slug") or _slug(payload["title"])
    result={"status":"published","kind":kind,"topic":selected,"title":payload["title"],
        "slug":slug,"url":f"{client.base_url}/{'receitas' if kind=='receita' else 'dicas'}/{slug}",
        "http_status":response["http_status"],"idempotent":response["idempotent"],
        "provider":model["provider"],"model":model["model"]}
    OUTPUT.mkdir(parents=True,exist_ok=True)
    (OUTPUT/f"{os.getenv('GITHUB_RUN_ID','local')}-{kind}.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False))
    return result


def main() -> int:
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--tipo",choices=["receita","dica"],required=True)
    parser.add_argument("--tema",default="automatico")
    parser.add_argument("--assunto",default="automatico")
    parser.add_argument("--subcategoria",default="")
    args=parser.parse_args()
    try:
        run(args.tipo,args.tema if args.tipo=="receita" else args.assunto,args.subcategoria,
            editorial_topic=args.tema if args.tipo=="dica" else "")
        return 0
    except Exception as exc:
        print(f"FALHA: {type(exc).__name__}: {exc}",file=sys.stderr)
        return 1

if __name__=="__main__":
    raise SystemExit(main())

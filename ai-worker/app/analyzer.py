"""Extract and reconcile review candidates from speaker-labelled transcript segments."""

from collections import Counter
from dataclasses import dataclass
from functools import cache
import hashlib
import json
from pathlib import Path
import re
import time

import httpx
from ollama import Client, ResponseError
from pydantic import ValidationError

from app.analysis_time import (
    DATE_PHRASES, call_clock, date_choices, earlier_deadline_anchor, event_times, literal_calendar_date,
    revised_event, task_deadline, unambiguous_date_deadline,
)
from app.schemas import CallAnalysis, Event, ExtractedTask, Extraction, PreviousAppointment, ReviewItem, Summary, Task, Transcript


MODEL_NAME = "qwen3:8b"
MODEL_DIGEST = "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41"
PROMPT_VERSION = "analysis-v13"
OPTIONS = {"temperature": 0, "num_ctx": 8192, "num_predict": 2048}
THINK = False
ANALYSIS_TIMEOUT = 30 * 60
# Qwen's byte-level tokenizer uses at most one token per UTF-8 byte.
# Reserve extra space for the Ollama chat template and special tokens.
TEMPLATE_TOKENS = 256
PROMPT_BUDGET = OPTIONS["num_ctx"] - OPTIONS["num_predict"] - TEMPLATE_TOKENS
PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"
ORDINAL = re.compile(r"(?:첫|두|세|네|[0-9]+)\s*번째")
DELIVERABLE = re.compile(r"자료|문서|초안|파일|링크|화면|캡[처쳐]")
DELIVERY_ACTION = re.compile(r"작성|제작|촬영|완성|제출|전달|공유|보내기")
APPOINTMENT = re.compile(r"회의|미팅|상담|면담|리허설|방문|행사|워크숍|세미나|시연|점검")
DELIVERY_TITLE = re.compile(r"(?:발송|송부|제출|전달|공유|보내기)$")
UNTIMED_DELIVERY = re.compile(
    r"^(?:네[,.\s]+)?(?P<item>[^.!?]{1,60}?)[은는을를]\s+제가\s+보내겠습니다[.!?]\s*"
    r"(?:며칠까지|(?:발송\s*)?기한[은을])[^.!?]*정하지\s*않"
)
DELIVERY_WITHDRAWAL = re.compile(r"취소|철회|보내지\s*않|보낼\s*필요\s*없|(?:발송|전달|제출)하지\s*않")
BOOKED_BEFORE_CALL = re.compile(
    r"(?:지난번(?:에)?|전에|이미|미리|원래)[^.!?]{0,35}(?:잡|예약|확정|합의|정해)"
    r"|잡(?:혀|아)\s*(?:있던|있는|둔|놨던)|예약(?:해|돼)\s*(?:둔|있는|있던)"
)
RESCHEDULE_WORDS = re.compile(r"옮기|옮겨|변경|바꾸|미루|미뤄|당기|당겨")
ADJUSTED_DEADLINE = re.compile(r"당겨|늦춰|미뤄")
HANDOFF = re.compile(r" 및 (?:제출|전달|공유|보내기)$")
EVENT_VALUE_FIELDS = ("date_text", "time_text")
TEMPORAL_REVIEW_LABELS = {
    "date_text": "일정 날짜",
    "time_text": "일정 시각",
    "deadline_text": "할 일 기한",
}


def compact_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


@cache
def load_system_prompt():
    filename = PROMPT_VERSION.replace("-", "_") + ".txt"
    return (PROMPTS_DIR / filename).read_text(encoding="utf-8").strip()


@cache
def load_merge_prompt():
    filename = PROMPT_VERSION.replace("-", "_") + "_merge.txt"
    return (PROMPTS_DIR / filename).read_text(encoding="utf-8").strip()


def analysis_settings():
    schema = Extraction.model_json_schema()
    prompt = load_system_prompt()
    return {
        "model": MODEL_NAME,
        "prompt_version": PROMPT_VERSION,
        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        "merge_prompt_sha256": hashlib.sha256(load_merge_prompt().encode()).hexdigest(),
        "schema_version": CallAnalysis.model_fields["schema_version"].default,
        "schema_sha256": hashlib.sha256(compact_json(schema).encode()).hexdigest(),
        "date_grammar": "literal_korean_calendar_and_clock",
        "options": OPTIONS.copy(),
        "think": THINK,
        "prompt_byte_budget": PROMPT_BUDGET,
        "merge_strategy": "bounded",
        "timeout_seconds": ANALYSIS_TIMEOUT,
    }


@dataclass(frozen=True)
class RequestRecord:
    stage: str
    segment_ids: tuple[int, ...]
    start: float
    end: float
    prompt_bytes: int
    done_reason: str
    prompt_tokens: int | None
    output_tokens: int | None
    load_ns: int | None
    total_ns: int | None


@dataclass(frozen=True)
class AnalysisRun:
    result: CallAnalysis
    requests: tuple[RequestRecord, ...]


class AnalysisFailure(ValueError):
    def __init__(self, code, stage, segment_ids=(), requests=(), *, ungrounded_fields=()):
        super().__init__(code)
        self.code = code
        self.stage = stage
        self.segment_ids = tuple(segment_ids)
        self.requests = tuple(requests)
        self.ungrounded_fields = tuple(ungrounded_fields)


def local_client(port, timeout):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid Ollama loopback port")
    return Client(host=f"http://127.0.0.1:{port}", timeout=timeout,
                  follow_redirects=False, trust_env=False)


def byte_size(value):
    return len(value.encode("utf-8"))


def transcript_content(segments):
    return compact_json({"segments": [segment.model_dump(mode="json") for segment in segments]})


def extraction_schema(segments):
    schema = Extraction.model_json_schema()
    choices = date_choices(segments)
    if choices:
        # When full dates and abbreviated days coexist, the grammar can
        # prevent the model from joining the year/month to a different day.
        schema["$defs"]["ExtractedEvent"]["properties"]["date_text"] = {"enum": [*choices, None]}
    return schema


def split_large_segment(segment, capacity):
    # Preserve the original evidence ID. Only the text sent to the model
    # is divided, with each excerpt going into a separate request.
    overhead = byte_size(compact_json(segment.model_copy(update={"text": ""}).model_dump(mode="json")))
    capacity -= overhead
    text = segment.text
    while text:
        low, high = 0, min(len(text), max(capacity, 0))
        while low < high:
            middle = (low + high + 1) // 2
            if byte_size(compact_json(text[:middle])) - 2 <= capacity:
                low = middle
            else:
                high = middle - 1
        if not low:
            raise AnalysisFailure("INPUT_TOO_LONG", "planning", [segment.segment_id])
        if low < len(text):
            word_break = text.rfind(" ", 0, low)
            if word_break > 0:
                low = word_break
        yield segment.model_copy(update={"text": text[:low].rstrip()})
        text = text[low:].lstrip()


def plan_chunks(segments, prompt, chunk_segments=None):
    if chunk_segments is not None and chunk_segments < 1:
        raise ValueError("Invalid chunk segment limit")
    # A comma per segment except the first, plus the wrapper and system prompt.
    capacity = PROMPT_BUDGET - byte_size(prompt) - byte_size('{"segments":[]}')
    excerpts, sizes = [], []
    for segment in segments:
        size = byte_size(compact_json(segment.model_dump(mode="json")))
        if size <= capacity:
            excerpts.append(segment)
            sizes.append(size + 1)
            continue
        for excerpt in split_large_segment(segment, capacity):
            excerpts.append(excerpt)
            sizes.append(byte_size(compact_json(excerpt.model_dump(mode="json"))) + 1)
    segments = excerpts
    chunks = []
    start = 0
    end = 0
    while end < len(segments):
        end = start
        remaining = capacity + 1
        while end < len(segments) and sizes[end] <= remaining:
            if chunk_segments is not None and end - start >= chunk_segments:
                break
            if end > start and segments[end - 1].segment_id == segments[end].segment_id:
                break
            remaining -= sizes[end]
            end += 1
        if end == start:
            raise AnalysisFailure("INPUT_TOO_LONG", "planning", [segments[start].segment_id])
        chunks.append(segments[start:end])
        if (end < len(segments) and end - start > 1
                and segments[end - 1].segment_id != segments[end].segment_id
                and sizes[end - 1] + sizes[end] <= capacity + 1):
            start = end - 1
        else:
            start = end
    return chunks


def evidence_texts(item, segments):
    ids = set(item.segment_ids)
    return [segment.text for segment_id, segment in segments.items() if segment_id in ids]


def valid_evidence_ids(extraction, segments):
    for item in (extraction.summary, *(item for group in extraction.items() for item in group)):
        ids = set(item.segment_ids)
        if len(ids) != len(item.segment_ids) or not ids.issubset(segments):
            return False
    return all(task.assignee_segment_id is None or task.assignee_segment_id in task.segment_ids
               for task in extraction.tasks)


def cite_adjacent_task_acceptances(extraction, segments, local_date):
    tasks = []
    for task in extraction.tasks:
        owner_id = task.assignee_segment_id
        if task.status == "confirmed" and owner_id in segments and owner_id not in task.segment_ids:
            request = segments.get(owner_id - 1)
            acceptance = segments[owner_id]
            if (request and request.segment_id in task.segment_ids and len(task.segment_ids) < 10
                    and request.speaker and acceptance.speaker and request.speaker != acceptance.speaker
                    and re.search(r"주세요|부탁합니다", request.text)
                    and re.match(r"(?:네[, .]+)?(?:제가|내가)\s", acceptance.text)
                    and re.search(r"게요\b|겠습니다", acceptance.text)):
                task = task.model_copy(update={"segment_ids": sorted([*task.segment_ids, owner_id])})
            else:
                task = cite_task_deadline_correction(task, segments, local_date)
        tasks.append(task)
    return extraction.model_copy(update={"tasks": tasks})


def cite_task_deadline_correction(task, segments, local_date):
    correction = segments[task.assignee_segment_id]
    offer = segments.get(correction.segment_id - 1)
    acceptance = segments.get(correction.segment_id + 1)
    if (offer and acceptance and acceptance.segment_id in task.segment_ids
            and offer.speaker and offer.speaker == acceptance.speaker != correction.speaker
            and task.deadline_text and task.deadline_text in correction.text
            and ADJUSTED_DEADLINE.search(correction.text)
            and re.search(r"^(?:네[, .]+)?[^.!?]*면 돼", acceptance.text)
            and re.search(r"(?:제가|내가)\s[^.!?]*(?:보낼까|드릴까|전달할까)", offer.text)
            and set(DELIVERABLE.findall(task.title)).intersection(DELIVERABLE.findall(offer.text))):
        ids = sorted(set(task.segment_ids) | {offer.segment_id, correction.segment_id})
        if len(ids) < 10:
            deliverables = set(DELIVERABLE.findall(task.title))
            earlier = [
                segment for segment in segments.values()
                if segment.segment_id < offer.segment_id
                and len(deliverables.intersection(DELIVERABLE.findall(segment.text))) >= 2
            ]
            anchor = earlier_deadline_anchor(task.deadline_text, offer.text, correction.text, earlier, local_date)
            if anchor is not None:
                ids = sorted(set(ids) | {anchor})
        if len(ids) <= 10:
            return task.model_copy(update={"segment_ids": ids, "assignee_segment_id": acceptance.segment_id})
    return task.model_copy(update={"assignee_segment_id": None})


def resolve_cancellation(extraction, segments):
    if len(extraction.events) != 2:
        return extraction
    original, cancelled = sorted(extraction.events, key=lambda event: event.status == "cancelled")
    if original.status == "cancelled" or cancelled.status != "cancelled" or original.title != cancelled.title:
        return extraction
    if (cancelled.date_text not in {None, original.date_text}
            or cancelled.time_text not in {None, original.time_text}):
        return extraction
    cue = re.compile(
        rf"방금\s*(?:정한|합의한|잡은)\s+{re.escape(original.title)}(?:은|는|을|를)\s*"
        r"취소(?:합니다|하겠습니다|하죠|했습니다)(?=[\s.!?]|$)"
    )
    original_ids = set(original.segment_ids)
    cancelled_ids = set(cancelled.segment_ids)
    earlier = min(segments[segment_id].start for segment_id in original_ids)
    if not any(segments[segment_id].start > earlier and cue.search(segments[segment_id].text)
               for segment_id in cancelled_ids):
        return extraction
    ids = [i for i in segments if i in original_ids or i in cancelled_ids]
    if len(ids) > 10:
        return extraction
    event = cancelled.model_copy(update={
        "date_text": original.date_text, "time_text": original.time_text, "segment_ids": ids,
    })
    return extraction.model_copy(update={"events": [event]})


def unmatched_fields(item, fields, segments):
    texts = evidence_texts(item, segments)
    for field in fields:
        value = getattr(item, field)
        if value is not None and not any(value in text for text in texts):
            yield field, tuple(item.segment_ids)


def literal_spacing(value, texts):
    pattern = re.compile(r"\s*".join(re.escape(character) for character in value if not character.isspace()))
    matches = {match[0] for text in texts for match in pattern.finditer(text)}
    return next(iter(matches)) if len(matches) == 1 else None


def grounded_event(event, segments):
    return not any(unmatched_fields(event, EVENT_VALUE_FIELDS, segments))


def separate_ordinal_evidence(extraction, segments):
    if len(extraction.events) < 2:
        return extraction
    # A turn explicitly naming just one numbered appointment and its date
    # and time can only support the matching appointment.
    owners = {}
    for segment_id, segment in segments.items():
        ordinal = ORDINAL.match(segment.text)
        if not ordinal or len(ORDINAL.findall(segment.text)) != 1:
            continue
        dates = [match[0] for match in DATE_PHRASES.finditer(segment.text)]
        if len(dates) != 1:
            continue
        matches = [
            index for index, event in enumerate(extraction.events)
            if ordinal[0] in event.title and event.date_text == dates[0]
            and event.time_text and event.time_text in segment.text
        ]
        if len(matches) == 1:
            owners[segment_id] = matches[0]
    if not owners:
        return extraction
    events = []
    for index, event in enumerate(extraction.events):
        ids = [segment_id for segment_id in event.segment_ids if owners.get(segment_id, index) == index]
        pruned = event.model_copy(update={"segment_ids": ids})
        events.append(pruned if ids and grounded_event(pruned, segments) else event)
    return extraction.model_copy(update={"events": events})


def ungrounded_fields(extraction, segments):
    for items, fields in (
        (extraction.events, EVENT_VALUE_FIELDS),
        (extraction.tasks, ("deadline_text",)),
        (extraction.contract_mentions, ("text",)),
    ):
        for item in items:
            yield from unmatched_fields(item, fields, segments)


def prior_task_deadline(task, previous, texts):
    matches = {
        candidate.deadline_text for part in previous for candidate in part.tasks
        if candidate.status == "confirmed" and candidate.title == task.title
        and candidate.assignee_segment_id == task.assignee_segment_id
        and set(candidate.segment_ids) == set(task.segment_ids)
        and candidate.deadline_text and any(candidate.deadline_text in text for text in texts)
    }
    return next(iter(matches)) if len(matches) == 1 else None


def review_unmatched_times(extraction, segments, local_date=None, previous=()):
    """Keep an unresolved proposal and its own citations without its unsupported values."""
    updates = {}
    reviews = []
    for group, fields in (("events", EVENT_VALUE_FIELDS), ("tasks", ("deadline_text",))):
        items = []
        for item in getattr(extraction, group):
            # Resolving a cancellation requires keeping the strict association checks.
            missing = ([] if item.status == "cancelled"
                       else [field for field, _ in unmatched_fields(item, fields, segments)])
            for field in missing[:]:
                value = getattr(item, field)
                texts = evidence_texts(item, segments)
                literal = None
                if field == "deadline_text":
                    literal = literal_spacing(value, texts)
                    if literal is None and item.status == "confirmed":
                        literal = prior_task_deadline(item, previous, texts)
                elif field == "date_text":
                    literal = literal_calendar_date(value, local_date, texts)
                if literal is not None:
                    item = item.model_copy(update={field: literal})
                    missing.remove(field)
            if missing:
                label = "·".join(TEMPORAL_REVIEW_LABELS[field] for field in missing)
                reviews.append(ReviewItem(
                    reason=f"인용 구간에서 {label} 확인이 필요합니다.",
                    segment_ids=item.segment_ids,
                ))
                item = item.model_copy(update=dict.fromkeys(missing) | {"status": "uncertain"})
            items.append(item)
        updates[group] = items
    if not reviews:
        return extraction.model_copy(update=updates)

    # The draft summary can repeat the same unsupported values. Show cited
    # excerpts instead of carrying its assertions into the recovered result.
    excerpts = [f"“{text[:300]}{'…' if len(text) > 300 else ''}”"
                for text in evidence_texts(extraction.summary, segments)]
    summary = extraction.summary.model_copy(update={
        "text": "시각 확인이 필요한 후보가 있습니다. 인용한 전사 발췌\n" + "\n".join(excerpts),
    })
    return extraction.model_copy(update=updates | {
        "summary": summary, "needs_review": [*extraction.needs_review, *reviews],
    })


def merge_duplicates(items):
    merged = []
    for item in items:
        value = item.model_dump(exclude={"segment_ids"})
        for index, existing in enumerate(merged):
            ids = sorted(set(existing.segment_ids) | set(item.segment_ids))
            if (set(existing.segment_ids).intersection(item.segment_ids) and len(ids) <= 10
                    and value == existing.model_dump(exclude={"segment_ids"})):
                merged[index] = existing.model_copy(update={"segment_ids": ids})
                break
        else:
            merged.append(item)
    return merged


def reconcile_task_handoffs(items, segments):
    """Collapse a split hand-off when the adjacent evidence explicitly revises its deadline."""
    tasks = merge_duplicates(items)
    replacements = {}
    for earlier_index, earlier in enumerate(tasks):
        if earlier.status != "uncertain" or earlier.deadline_text or earlier.assignee_segment_id is None:
            continue
        speaker = segments[earlier.assignee_segment_id].speaker
        if speaker is None:
            continue
        matches = [
            index for index, later in enumerate(tasks)
            if later.status == "confirmed" and later.deadline_text and later.assignee_segment_id is not None
            and segments[later.assignee_segment_id].speaker == speaker
            and HANDOFF.sub("", later.title) == earlier.title != later.title
            and max(earlier.segment_ids) + 1 == min(later.segment_ids)
            and len(earlier.segment_ids) + len(later.segment_ids) <= 10
            and any(ADJUSTED_DEADLINE.search(text) for text in evidence_texts(later, segments))
        ]
        if len(matches) == 1:
            replacements[earlier_index] = matches[0]
    counts = Counter(replacements.values())
    replacements = {earlier: later for earlier, later in replacements.items() if counts[later] == 1}
    for earlier_index, later_index in replacements.items():
        earlier, later = tasks[earlier_index], tasks[later_index]
        tasks[later_index] = later.model_copy(update={
            "segment_ids": sorted(set(earlier.segment_ids) | set(later.segment_ids)),
            "assignee_segment_id": earlier.assignee_segment_id,
        })
    return [task for index, task in enumerate(tasks) if index not in replacements]


def merge_preserves_evidence(extractions, final):
    # An unresolved event or task can move to human review. Verbatim contract
    # observations must survive as observations, including conflicting values.
    destinations = (
        final.events + final.needs_review, final.tasks + final.needs_review,
        final.contract_mentions, final.needs_review,
    )
    for extraction in extractions:
        for group, target in zip(extraction.items(), destinations, strict=True):
            for item in group:
                if not any(set(item.segment_ids).issubset(other.segment_ids)
                           and getattr(item, "text", None) == getattr(other, "text", None)
                           for other in target):
                    return False
    return True


def retain_chunk_reviews(extractions, final):
    reviews = list(final.needs_review)
    for extraction in extractions:
        for review in extraction.needs_review:
            if not any(set(review.segment_ids).issubset(item.segment_ids) for item in reviews):
                reviews.append(review)
    return final.model_copy(update={"needs_review": reviews})


def review_uncovered_candidates(extractions, final):
    reviews = list(final.needs_review)
    for part in extractions:
        for label, source, target in (
            ("일정", part.events, final.events), ("할 일", part.tasks, final.tasks),
        ):
            for item in source:
                if not any(set(item.segment_ids).issubset(candidate.segment_ids) for candidate in target + reviews):
                    reviews.append(ReviewItem(
                        reason=f"구간 추출의 {label} 변경 또는 합의 여부 확인",
                        segment_ids=item.segment_ids,
                    ))
    return final.model_copy(update={"needs_review": reviews})


def merge_evidence(extractions, segments, positions):
    candidate_ids = {
        segment_id
        for part in extractions for group in (part.events, part.tasks, part.contract_mentions) for item in group
        for segment_id in item.segment_ids
    }
    context_ids = {
        segment_id
        for part in extractions for item in (part.summary, *part.needs_review)
        for segment_id in item.segment_ids
    }
    seen = set()
    evidence = []
    for segment_id in sorted(candidate_ids | context_ids, key=positions.__getitem__):
        segment = segments[segment_id]
        value = (segment.speaker, segment.text)
        # Keep every candidate reference. Identical summary/review context
        # can share one turn in the prompt; interim reviews keep their IDs.
        if segment.segment_id in candidate_ids or (segment.segment_id in context_ids and value not in seen):
            evidence.append(segment)
            seen.add(value)
    return evidence


def review_unmerged_parts(parts):
    """Preserve findings when the remaining evidence cannot be compared together."""
    heading = "구간별 요약 · 구간 간 일정·할 일 변경 및 취소 확인 필요"
    omitted = "나머지 내용은 전사와 확인 항목에서 확인할 수 있습니다."
    available = 4000 - len(heading) - len(omitted) - 2
    lines = [heading]
    ids = set()
    for part in parts:
        combined_ids = ids | set(part.summary.segment_ids)
        if len(combined_ids) > 10 or len(part.summary.text) > available:
            continue
        lines.append(part.summary.text)
        ids = combined_ids
        available -= len(part.summary.text) + 1
    if len(lines) - 1 < len(parts):
        lines.append(omitted)
    if not ids:
        first = parts[0].summary
        lines.insert(1, first.text[:available - 1] + "…")
        ids.update(first.segment_ids)
    return Extraction(
        summary=Summary(text="\n".join(lines), segment_ids=sorted(ids)),
        events=[
            event if event.status == "cancelled" else event.model_copy(update={"status": "uncertain"})
            for part in parts for event in part.events
        ],
        tasks=[],
        contract_mentions=[item for part in parts for item in part.contract_mentions],
        needs_review=[
            item for part in parts for item in part.needs_review
        ] + [
            ReviewItem(reason=f"{task.title} 할 일의 변경·취소 및 기한 확인", segment_ids=task.segment_ids)
            for part in parts for task in part.tasks
        ],
    )


def reconcile_extractions(extractions, transcript, prompt, extract, requests):
    positions = {segment.segment_id: index for index, segment in enumerate(transcript.segments)}
    segments = {segment.segment_id: segment for segment in transcript.segments}
    rules = load_merge_prompt()
    _, separator, examples = prompt.partition("\n\n예시\n")
    full_prompt = rules + separator + examples

    def try_merge(parts, *, partitioned=False):
        evidence = merge_evidence(parts, segments, positions)
        content = transcript_content(evidence)
        size = byte_size(content)
        # Fit more original evidence by dropping examples before splitting
        # the comparison. The extraction rules and response schema still apply.
        system = full_prompt if byte_size(full_prompt) + size <= PROMPT_BUDGET else rules
        if byte_size(system) + size > PROMPT_BUDGET:
            return None
        limited_comparison = partitioned or system != full_prompt
        try:
            joined = extract("merge", system, content, evidence, previous=parts)
        except AnalysisFailure as error:
            if error.code == "INCOMPLETE_RESPONSE" and requests[-1].done_reason == "length":
                return None
            if limited_comparison and error.code == "INVALID_EVIDENCE":
                # A failed comparison adds no findings. Its individually
                # validated inputs can still be presented for review.
                return None
            raise
        joined = retain_chunk_reviews(parts, joined)
        if limited_comparison and not partitioned and (joined.events or joined.tasks):
            # The complete cited comparison ran without examples. Preserve
            # uncovered intermediate proposals for review instead of restoring them.
            joined = review_uncovered_candidates(parts, joined)
        if not merge_preserves_evidence(parts, joined):
            if limited_comparison:
                return None
            raise AnalysisFailure("INCOMPLETE_MERGE", "merge", [s.segment_id for s in evidence], requests)
        return joined

    # Prefer comparing all cited turns in their original order when they fit.
    final = try_merge(extractions)
    if final is not None:
        return final
    if len(extractions) == 2:
        return review_unmerged_parts(extractions)

    # Each successful comparison reduces the number of pending results.
    pending = []
    for part in extractions:
        pending.append(part)
        while len(pending) > 1:
            joined = try_merge(pending[-2:], partitioned=True)
            if joined is None:
                break
            pending[-2:] = [joined]
    if len(pending) == 1:
        return pending[0]
    if 2 < len(pending) < len(extractions):
        final = try_merge(pending, partitioned=True)
        if final is not None:
            return final
    return review_unmerged_parts(pending)


def normalize(extraction, transcript):
    segments = {segment.segment_id: segment for segment in transcript.segments}
    zone, local_date = call_clock(transcript)
    events = []
    tasks = []
    reviews = list(extraction.needs_review)
    summary = extraction.summary
    unique_events = merge_duplicates(extraction.events)
    for event in unique_events:
        if event.status != "cancelled" and (
            DELIVERY_TITLE.search(event.title)
            or (DELIVERABLE.search(event.title) and DELIVERY_ACTION.search(event.title)
                and not APPOINTMENT.search(event.title))
        ):
            reviews.append(ReviewItem(reason="산출물 작업 또는 전달 기한의 분류 확인", segment_ids=event.segment_ids))
            continue
        evidence = evidence_texts(event, segments)
        if len(unique_events) == 1 and event.status != "uncertain":
            event, changed = revised_event(event, local_date, evidence)
            if changed and event.status == "confirmed" and event.date_text not in summary.text:
                text = f"{summary.text} {event.title} 일정은 {event.date_text}로 변경되었습니다."
                ids = sorted(set(summary.segment_ids) | set(event.segment_ids))
                if len(ids) <= 10 and len(text) <= 4000:
                    summary = Summary(text=text, segment_ids=ids)
        start_at, end_at = event_times(event, zone, local_date, evidence)
        if event.status != "cancelled" and (event.status != "confirmed" or start_at is None):
            reviews.append(ReviewItem(reason="일정의 합의 여부 또는 약속 시각 확인", segment_ids=event.segment_ids))
        previous_start = None
        previous = None
        if (any(BOOKED_BEFORE_CALL.search(text) for text in evidence)
                and any(RESCHEDULE_WORDS.search(text) for text in evidence)):
            previous = event.previous
            if previous is None and len(unique_events) == 1:
                previous = PreviousAppointment(date_text=None, time_text=None)
        if previous is not None:
            if all(value and any(value in text for text in evidence) for value in
                   (previous.date_text, previous.time_text)):
                previous_start, _ = event_times(previous, zone, local_date, evidence)
        events.append(Event(**event.model_dump(exclude={"previous"}), previous=previous,
                            start_at=start_at, end_at=end_at,
                            previous_start_at=previous_start))
    for task in reconcile_task_handoffs(extraction.tasks, segments):
        for event in events:
            prefix = event.title + " 일정 및 "
            if (event.status == "confirmed" and task.title.startswith(prefix)
                    and DELIVERY_TITLE.search(task.title)):
                task = task.model_copy(update={"title": task.title.removeprefix(prefix)})
                break
        if any(
            event.status == "confirmed" and event.start_at is not None and event.time_text
            and task.deadline_text and task.deadline_text.endswith(event.time_text)
            and set(task.segment_ids).issubset(event.segment_ids)
            and any(
                re.search(r"그때|그 시간에|회의에서|리허설에서", text)
                and not re.search(r"(?:제가|내가)\s[^.!?]*(?:겠습니다|할게|보낼게|드릴게)", text)
                for text in evidence_texts(task, segments)
            )
            for event in events
        ):
            continue
        owner_id = task.assignee_segment_id
        assignee = segments[owner_id].speaker if owner_id is not None else None
        evidence = evidence_texts(task, segments)
        deadline = task.deadline_text
        if deadline is None and task.status == "confirmed" and owner_id is not None:
            deadline = unambiguous_date_deadline(segments[owner_id].text, zone, local_date, evidence)
        due_at = task_deadline(deadline, zone, local_date, evidence)
        if task.status != "cancelled" and (
            task.status != "confirmed" or assignee is None or (task.deadline_text and due_at is None)
        ):
            reviews.append(ReviewItem(reason="할 일의 합의 여부, 담당자 또는 기한 확인", segment_ids=task.segment_ids))
        tasks.append(Task(**task.model_copy(update={"deadline_text": deadline}).model_dump(),
                          assignee=assignee, due_at=due_at))
    # Preserve a directly accepted delivery even when the model only kept a review note.
    for acceptance in transcript.segments:
        if len(tasks) >= 10:
            break
        match = UNTIMED_DELIVERY.match(acceptance.text)
        request = segments.get(acceptance.segment_id - 1)
        if (not match or request is None or match["item"] not in request.text
                or not re.search(r"보내\s*주|보내실", request.text)):
            continue
        if any(acceptance.segment_id in task.segment_ids or match["item"] in task.title for task in tasks):
            continue
        if any(DELIVERY_WITHDRAWAL.search(segment.text) or match["item"] in segment.text
               for segment in transcript.segments if segment.segment_id > acceptance.segment_id):
            continue
        task = ExtractedTask(title=match["item"] + " 전달", status="confirmed", deadline_text=None,
                             assignee_segment_id=acceptance.segment_id,
                             segment_ids=[request.segment_id, acceptance.segment_id])
        tasks.append(Task(**task.model_dump(), assignee=acceptance.speaker, due_at=None))
    return CallAnalysis(summary=summary, events=events, tasks=tasks,
                        contract_mentions=merge_duplicates(extraction.contract_mentions),
                        needs_review=merge_duplicates(reviews))


def analyze_transcript(transcript: Transcript, *, port=11434, chunk_segments=None, observe=None) -> AnalysisRun:
    if not isinstance(transcript, Transcript) or not transcript.segments:
        raise ValueError("Expected a nonempty structured transcript")
    deadline = time.monotonic() + ANALYSIS_TIMEOUT
    prompt = load_system_prompt()
    chunks = plan_chunks(transcript.segments, prompt, chunk_segments)
    _, local_date = call_clock(transcript)
    requests = []
    def extract(stage, system, content, segments, *, previous=()):
        scope = {segment.segment_id: segment for segment in segments}
        size = byte_size(system) + byte_size(content)
        if size > PROMPT_BUDGET:
            raise AnalysisFailure("PROMPT_TOO_LONG", stage, scope, requests)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AnalysisFailure("TIMEOUT", stage, scope, requests)
        try:
            with local_client(port, remaining) as client:
                response = client.chat(
                    model=MODEL_NAME, format=extraction_schema(segments), options=OPTIONS, think=THINK, stream=False,
                    messages=[{"role": "system", "content": system}, {"role": "user", "content": content}],
                )
        except (TimeoutError, httpx.TimeoutException):
            raise AnalysisFailure("TIMEOUT", stage, scope, requests) from None
        except KeyboardInterrupt:
            raise AnalysisFailure("CANCELLED", stage, scope, requests) from None
        except ResponseError as error:
            message = str(error).lower()
            code = "OOM" if "out of memory" in message or "unable to allocate" in message else "MODEL_ERROR"
            raise AnalysisFailure(code, stage, scope, requests) from None
        except (ConnectionError, httpx.HTTPError, ValidationError):
            raise AnalysisFailure("MODEL_ERROR", stage, scope, requests) from None
        requests.append(RequestRecord(
            stage, tuple(scope), segments[0].start, max(segment.end for segment in segments),
            size, response.done_reason, response.prompt_eval_count, response.eval_count,
            response.load_duration, response.total_duration,
        ))
        if observe is not None:
            observe(requests[-1], response.message.content)
        if time.monotonic() >= deadline:
            raise AnalysisFailure("TIMEOUT", stage, scope, requests)
        if not response.done or response.done_reason != "stop" or getattr(response.message, "tool_calls", None):
            raise AnalysisFailure("INCOMPLETE_RESPONSE", stage, scope, requests)
        if (response.prompt_eval_count is not None
                and response.prompt_eval_count > size + TEMPLATE_TOKENS):
            raise AnalysisFailure("PROMPT_BUDGET_MISMATCH", stage, scope, requests)
        try:
            result = Extraction.model_validate_json(response.message.content)
        except ValidationError:
            raise AnalysisFailure("INVALID_JSON", stage, scope, requests) from None
        result = cite_adjacent_task_acceptances(result, scope, local_date)
        if not valid_evidence_ids(result, scope):
            raise AnalysisFailure("INVALID_EVIDENCE", stage, scope, requests)
        result = resolve_cancellation(result, scope)
        result = separate_ordinal_evidence(result, scope)
        result = review_unmatched_times(result, scope, local_date, previous)
        mismatches = tuple(ungrounded_fields(result, scope))
        if mismatches:
            raise AnalysisFailure("UNGROUNDED_VALUE", stage, scope, requests, ungrounded_fields=mismatches)
        return result

    extractions = []
    for number, chunk in enumerate(chunks, 1):
        extractions.append(extract(f"chunk:{number}", prompt, transcript_content(chunk), chunk))
    final = extractions[0]
    if len(extractions) > 1:
        final = reconcile_extractions(extractions, transcript, prompt, extract, requests)
    result = normalize(final, transcript)
    if time.monotonic() >= deadline:
        raise AnalysisFailure("TIMEOUT", "finalize", requests=requests)
    return AnalysisRun(result, tuple(requests))


if __name__ == "__main__":
    import sys

    from app.evaluate_analysis import main

    raise SystemExit(main(["T01", *sys.argv[1:]]))

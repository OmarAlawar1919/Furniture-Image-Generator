"""Unit tests for FurnitureWorkflow — mocked models only."""

from __future__ import annotations

from PIL import Image

from app.schemas.workflow import ClassificationLabel, WorkflowStatus
from app.services.furniture_workflow import FurnitureWorkflow
from tests.conftest import build_workflow


def test_furniture_prompt_classification_routes_to_generation_when_specs_present():
    workflow, classifier, qwen, generator, _ = build_workflow(
        classify_label="furniture",
        qwen_yes=True,
        qwen_message="Generating now.",
    )
    result = workflow.process(prompt="A blue oak dining chair, 45cm seat height")

    assert result.status == WorkflowStatus.GENERATED
    assert result.classification == ClassificationLabel.FURNITURE
    assert result.image is not None
    assert result.pending_state is None
    assert generator.prompts
    assert classifier.calls


def test_unsupported_prompt_handling():
    workflow, _, _, generator, editor = build_workflow(
        classify_label="none of them",
        classify_score=0.9,
    )
    result = workflow.process(prompt="write a poem about the ocean")

    assert result.status == WorkflowStatus.UNSUPPORTED
    assert result.classification == ClassificationLabel.NONE
    assert result.image is None
    assert generator.prompts == []
    assert editor.calls == []


def test_low_confidence_classification_becomes_unsupported():
    workflow, _, _, _, _ = build_workflow(
        classify_label="furniture",
        classify_score=0.10,
    )
    result = workflow.process(prompt="something vague")
    assert result.status == WorkflowStatus.UNSUPPORTED
    assert result.classification == ClassificationLabel.NONE


def test_missing_specifications_awaits_user_decision():
    workflow, _, qwen, generator, _ = build_workflow(
        classify_label="furniture",
        qwen_yes=False,
        qwen_message="Would you like to add material or color details?",
    )
    result = workflow.process(prompt="create an image of a chair")

    assert result.status == WorkflowStatus.AWAITING_USER_DECISION
    assert result.image is None
    assert result.pending_state is not None
    assert result.pending_state.original_prompt == "create an image of a chair"
    assert "details" in result.assistant_message.lower() or result.assistant_message
    assert generator.prompts == []
    assert any("YES or NO" in c[0] for c in qwen.calls)


def test_image_generation_flow_after_decline_followup():
    workflow, _, _, generator, _ = build_workflow(
        classify_label="furniture",
        qwen_yes=False,
        qwen_message="Generating now.",
    )
    first = workflow.process(prompt="create an image of a chair")
    assert first.status == WorkflowStatus.AWAITING_USER_DECISION

    second = workflow.process(
        prompt="no",
        pending_state=first.pending_state,
    )
    assert second.status == WorkflowStatus.GENERATED
    assert second.image is not None
    assert generator.prompts == ["create an image of a chair"]


def test_decline_does_not_match_substring_another():
    """Regression: notebook used `\"no\" in text` which matched 'another'."""
    workflow, _, _, generator, _ = build_workflow(
        classify_label="furniture",
        qwen_yes=False,
        qwen_message="Generating now.",
    )
    first = workflow.process(prompt="create an image of a chair")
    second = workflow.process(
        prompt="another oak chair with linen upholstery",
        pending_state=first.pending_state,
    )
    assert second.status == WorkflowStatus.GENERATED
    assert generator.prompts == ["another oak chair with linen upholstery"]


def test_edit_flow_with_uploaded_image():
    workflow, _, _, _, editor = build_workflow(
        classify_label="editing a furniture Image",
        qwen_yes=True,
    )
    uploaded = Image.new("RGB", (40, 40), color=(9, 9, 9))
    result = workflow.process(
        prompt="change the chair color to dark green velvet",
        uploaded_image=uploaded,
    )
    assert result.status == WorkflowStatus.EDITED
    assert result.classification == ClassificationLabel.EDITING
    assert result.image is not None
    assert len(editor.calls) == 1


def test_rearrangement_flow_with_conversation_image():
    workflow, _, _, _, editor = build_workflow(
        classify_label="rearrangement",
        qwen_yes=True,
    )
    latest = Image.new("RGB", (48, 48), color=(5, 5, 5))
    result = workflow.process(
        prompt="move the sofa to the left wall and put the coffee table in the center",
        latest_conversation_image=latest,
    )
    assert result.status == WorkflowStatus.EDITED
    assert result.classification == ClassificationLabel.REARRANGEMENT
    assert result.image is not None
    assert editor.calls


def test_missing_source_image_for_edit():
    workflow, _, _, _, editor = build_workflow(
        classify_label="editing a furniture Image",
        qwen_yes=True,
    )
    result = workflow.process(prompt="change the chair to blue")
    assert result.status == WorkflowStatus.NEED_IMAGE
    assert result.image is None
    assert editor.calls == []


def test_vague_rearrangement_pending_followup():
    workflow, _, qwen, _, editor = build_workflow(
        classify_label="rearrangement",
        qwen_yes=False,
        qwen_message="What should move where?",
    )
    uploaded = Image.new("RGB", (16, 16), color=(3, 3, 3))
    first = workflow.process(
        prompt="rearrange the furniture",
        uploaded_image=uploaded,
    )
    assert first.status == WorkflowStatus.AWAITING_REARRANGEMENT
    assert first.pending_state is not None
    assert first.pending_state.source_image is not None
    assert editor.calls == []

    second = workflow.process(
        prompt="put the lamp on the desk",
        pending_state=first.pending_state,
    )
    assert second.status == WorkflowStatus.EDITED
    assert second.image is not None
    assert editor.calls[0][1] == "put the lamp on the desk"


def test_vague_edit_pending_followup():
    workflow, _, _, _, editor = build_workflow(
        classify_label="editing a furniture Image",
        qwen_yes=False,
        qwen_message="What edit do you want?",
    )
    uploaded = Image.new("RGB", (16, 16), color=(7, 7, 7))
    first = workflow.process(
        prompt="edit this furniture image",
        uploaded_image=uploaded,
    )
    assert first.status == WorkflowStatus.AWAITING_EDIT

    second = workflow.process(
        prompt="make the fabric red",
        pending_state=first.pending_state,
    )
    assert second.status == WorkflowStatus.EDITED
    assert editor.calls[0][1] == "make the fabric red"


def test_no_shared_last_generated_image_state():
    """Two workflow instances must not share image memory."""
    workflow_a, *_ = build_workflow(classify_label="furniture", qwen_yes=True)
    workflow_b, *_ = build_workflow(
        classify_label="editing a furniture Image",
        qwen_yes=True,
    )

    gen = workflow_a.process(prompt="A detailed walnut armchair with brass legs")
    assert gen.status == WorkflowStatus.GENERATED
    assert gen.image is not None

    # workflow_b has no conversation image passed — must need_image
    edit = workflow_b.process(prompt="change the chair color to blue")
    assert edit.status == WorkflowStatus.NEED_IMAGE

    # Explicitly passing conversation image works without any global
    edit_ok = workflow_b.process(
        prompt="change the chair color to blue",
        latest_conversation_image=gen.image,
    )
    assert edit_ok.status == WorkflowStatus.EDITED

    # Ensure FurnitureWorkflow class has no last_generated_image attribute
    assert not hasattr(FurnitureWorkflow, "last_generated_image")
    assert "last_generated_image" not in workflow_a.__dict__


def test_furniture_blacklist_rejects_animals():
    workflow, _, _, generator, _ = build_workflow(
        classify_label="furniture",
        qwen_yes=True,
    )
    result = workflow.process(prompt="a wooden chair with a cat sitting on it")
    assert result.status == WorkflowStatus.UNSUPPORTED
    assert generator.prompts == []


def test_result_to_dict_structure():
    workflow, *_ = build_workflow(classify_label="furniture", qwen_yes=True)
    result = workflow.process(prompt="A red leather sofa, modern style, 2 meters wide")
    payload = result.to_dict(include_image=False)
    assert payload["status"] == "generated"
    assert payload["classification"] == "furniture"
    assert "assistant_message" in payload
    assert payload["pending_state"] is None

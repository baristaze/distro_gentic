"""A tool's files as the platform runs its tools: through the trust layer
and the platform's own tools manager, over the platform's root and the
store it wires when none is given. A tool that answers with text and an
image has the image kept as an attachment of its response step, and the
next call carries its bytes."""

import json
from pathlib import Path

from unit.test_call_files import PNG, VIEWER, Screenshot, files_of

from acme.infra.impl.local import InfraLocalImpl
from acme.om.agent_steps.types.agent_step import AgentStepType
from acme.om.agent_steps.types.content import ImageBlock, TextBlock
from acme.om.agent_steps.types.header import LoopOutcome
from acme.om.platform_root import PlatformRootOptions
from acme.om.storage.impl.memory import StorageMemoryImpl
from acme.om.tools.impl.attachments import AttachmentStoreSealedImpl
from acme.om.tools.types.tool import ToolFile
from acme.om.trust.impl.keys import KeyProbeAbsentImpl
from acme.om.trust.root import TrustLayer

from contracts.loops import call, reply, said
from contracts.platform_loops import platform_loop_over
from contracts.trust import Placement


async def test_a_tools_image_is_kept_with_its_response_and_the_next_call_carries_it(
    tmp_path: Path,
) -> None:
    storage, infra = StorageMemoryImpl(), InfraLocalImpl(tmp_path)
    trust = TrustLayer(storage, infra, placement=Placement(), probe=KeyProbeAbsentImpl())
    tool = Screenshot((ToolFile(name="screen.png", media_type="image/png", data=PNG),))
    loop = platform_loop_over(
        tmp_path,
        storage=storage,
        infra=infra,
        kinds=(VIEWER,),
        extra=(tool,),
        platform=PlatformRootOptions(tools_layer=trust.tools),
    )
    trust.build(loop.platform)
    store = loop.managers.attachment_store
    assert isinstance(store, AttachmentStoreSealedImpl), "the engine's, given none"
    agent_session_id = await loop.start("viewer")
    await loop.say(agent_session_id, "What is on the screen?")
    loop.anthropic.add(reply(call("screenshot")), reply(said("A login form.")))

    run = await loop.loops.run(loop.owner, agent_session_id)

    assert run.outcome is LoopOutcome.SUCCEEDED
    (answer,) = [
        s for s in await loop.history(agent_session_id) if s.type is AgentStepType.TOOL_RESPONSE
    ]
    (image,) = answer.children.attachments
    assert (image.name, image.media_type, image.size) == ("screen.png", "image/png", len(PNG))
    assert await store.read_bytes(loop.owner, agent_session_id, image) == PNG
    text, part = answer.as_tool_response().parts
    assert isinstance(text, TextBlock) and json.loads(text.text) == {"text": "a login form"}
    assert part == ImageBlock(attachment_id=image.id), "beside the text"
    _, after = loop.anthropic.calls
    assert files_of(after) == {image.id: PNG}, "the next call carries its bytes"

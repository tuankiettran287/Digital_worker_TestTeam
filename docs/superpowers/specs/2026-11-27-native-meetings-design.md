# Phòng họp DW trong workspace

User chose native integration in the existing platform and a chat-only pilot first. The current username/password/all-screen/multi-project work remains in scope. No voice or microphone integration is included in this milestone.

## Meeting contract

- A meeting belongs to exactly one assigned project. It has title, agenda, host, selected active DW appointments, state, rounds, ordered messages, draft/final minutes and action items. No fake seeded meetings or scripted opinions in the user demo.
- Users with project scope may read and participate; creating/advancing/concluding requires the host or project owner/assigner. Every endpoint checks current session/project permissions. A DW must be active in this project; never borrow another project's framework/knowledge.
- Starting a round triggers real Codex CLI contributions, one DW turn at a time, with role instructions and bounded project context plus previous contributions. Other workers continue through the existing durable queue. No shell/GitHub mutation is granted by a conversation.
- Each DW offers its own evidence-based perspective, open questions and proposals, and may respond to prior speakers. Missing facts are stated; an opinion never counts as team approval, verified CI, test-case approval or authority to merge.
- One contribution per selected DW per round; no unbounded autonomous conversation. Next rounds require host action and have a clear cap. A finished/failed/cancelled turn is persisted, and recovery must not duplicate an utterance or schedule two copies of the next turn.
- Discussion jobs are distinct from business actions. Do not create one unresolved WorkCase per utterance or inflate business dashboard/portfolio counters with turns. Actual accepted action items can become scoped DW jobs with meeting provenance, subject to the normal role/automation approval rules; human actions retain an accountable recipient and deadline.
- Host concludes with editable minutes, explicit decisions and confirmed actions. Proposed actions are not silently assigned, published to GitHub or presented as agreed decisions. Meeting read access never reveals passwords, tokens or another project's messages.

## UI

Add Cuộc họp navigation and meeting directory, create dialog (project, agenda, participants), and room view. Participant tiles show stable DW identity/role and actual queued/thinking/contributed state. Transcript identifies human/DW and time. Controls: send message, start next round, conclude, review minutes and record actions. Use the Fluent + liquid glass system already implemented. Error/empty/blocked states and keyboard/mobile behavior remain explicit.

Participation is text-only as explicitly chosen by the user. No speech synthesis, microphone input or conferencing with external platforms is included.

## Architecture

Use app/meetings.py for durable service/router and existing Runtime/CodexRunner for AI turns. Distinguish server-owned meeting_turn jobs and validate their DB association rather than trusting a user-provided task_kind. Add a bounded role-specific meeting prompt in roles.py. Mount routes in main after current_user. WorkCases/dashboard/portfolio ignore discussion-only turns. Frontend uses focused meetings.js/css and the normal session API.

## Verification

Role/project authorization, appointment changes, close during a turn, max rounds, idempotent completion/recovery, source separation and no side effects. Browser create/participant selection/conversation/minutes/actions plus page errors, empty/failed states and 390/1024/1440 layouts. Mock runners only in test fixtures; verify one real Codex turn separately if the local account permits. Keep UI demo mail off.

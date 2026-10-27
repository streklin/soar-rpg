---
name: project-management
description: >-
  Use this skill to maintain project memory across conversations, record user requests in memory.md, create and organize implementation plans in product-management/, and track project specifications in Readme.md.
---

# Project Management & Cross-Conversation Memory Workflow

This skill outlines the mandatory steps for managing project history, planning, and documentation across all agent interactions in this repository.

## 1. Updating `memory.md`
Whenever a conversation begins or a request is completed:
- Inspect `memory.md` at the project root.
- Append or update the entry for the current conversation / session:
  - Date and session summary
  - Key user requests and constraints
  - Architecture decisions made
  - Current status of the project and next steps

## 2. Managing Implementation Plans in `product-management/`
Whenever creating a plan, roadmap, or technical design:
- Store the plan document in the `product-management/` directory.
- Use a descriptive filename format: `<topic>_implementation_plan.md`.
- Include:
  - Context & Objective
  - Architecture & Component Design
  - Step-by-step implementation phases
  - Verification & testing criteria

## 3. Maintaining `Readme.md` Specifications
Whenever architectural specifications or components are introduced or modified:
- Update `Readme.md` in the project root to reflect:
  - Current architecture and component breakdown
  - Setup and execution instructions
  - Communication protocol specifications
  - Roadmap status

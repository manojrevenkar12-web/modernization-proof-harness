# 4. The agent fixes what tests expose, three tries, then people

## Context
A failing characterisation test is a precise bug report: inputs, legacy output, converted output. Sending each one
to an engineer is where a manual rewrite spends its hours.

## Decision
A failing procedure goes back to the converting agent with the failing cases, up to three times. A fix can
introduce another fault kind (configured rate); the tests run again after every fix. What still fails after three
tries is escalated to people. The dual run follows; nothing ships while a gate is red.

## Consequences
People see only what the agent could not fix. The fix rate and regression rate are assumptions in
`configs/agent.yml`; the ablation without the loop shows the hours it saves under them.

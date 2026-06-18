import os
import sys
import json
from pathlib import Path
from dotenv import load_dotenv

# Reconfigure stdout for UTF-8 to handle unicode tick marks and emojis
sys.stdout.reconfigure(encoding='utf-8')

# Load .env file for API keys
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(PROJECT_ROOT / ".env")

import asyncio
from google.adk.runners import InMemoryRunner
from google.genai import types
from google.adk.events.event import Event
from expense_agent.agent import app

def make_serializable(data):
    """Recursively clean objects to make them JSON serializable, converting bytes and Pydantic models."""
    if isinstance(data, dict):
        return {k: make_serializable(v) for k, v in data.items()}
    elif isinstance(data, list):
        return [make_serializable(v) for v in data]
    elif isinstance(data, bytes):
        try:
            return data.decode('utf-8')
        except UnicodeDecodeError:
            import base64
            return base64.b64encode(data).decode('utf-8')
    elif hasattr(data, "model_dump"):
        return make_serializable(data.model_dump(mode="json", exclude_none=True))
    elif hasattr(data, "__dict__"):
        return make_serializable(data.__dict__)
    return data

def map_event_to_agent_event(event: Event) -> dict:
    """Map ADK Event to AgentEvent schema compatible with grading."""
    author = event.node_name or event.author or "expense_approval_workflow"
    
    content_dict = {"role": "model", "parts": []}
    if event.content:
        content_dict = make_serializable(event.content)
    
    if "role" not in content_dict or not content_dict["role"]:
        content_dict["role"] = "model"
        
    parts = list(content_dict.get("parts", []))
    
    # Append structured outputs/metadata as text parts to give LLM judge context
    if event.actions and event.actions.route:
        parts.append({"text": f"[Route: {event.actions.route}]"})
    if event.actions and event.actions.state_delta:
        parts.append({"text": f"[State: {json.dumps(make_serializable(event.actions.state_delta))}]"})
    if event.output:
        parts.append({"text": f"[Output: {json.dumps(make_serializable(event.output))}]"})
        
    content_dict["parts"] = parts
    return {
        "author": author,
        "content": content_dict
    }

async def run_scenario(case: dict, runner: InMemoryRunner) -> dict:
    case_id = case["eval_case_id"]
    prompt_content = case["prompt"]
    
    user_id = f"user_{case_id}"
    session_id = f"session_{case_id}"
    
    # Create the session manually for the runner
    await runner.session_service.create_session(
        app_name=app.name,
        user_id=user_id,
        session_id=session_id
    )
    
    # Convert prompt content to genai Content object
    prompt_text = prompt_content["parts"][0]["text"]
    new_message = types.Content(
        role="user",
        parts=[types.Part.from_text(text=prompt_text)]
    )
    
    print(f"\n>>> Running Scenario: {case_id}")
    
    # Prepare turn lists
    turns = []
    current_turn_events = []
    
    # Add initial user query event to turn 0
    current_turn_events.append({
        "author": "user",
        "content": {
            "role": "user",
            "parts": [{"text": prompt_text}]
        }
    })
    
    # Run first turn
    interrupt_id = None
    async for event in runner.run_async(
        user_id=user_id,
        session_id=session_id,
        new_message=new_message
    ):
        print(f"  Yielded: author={event.author}, node={event.node_name}")
        current_turn_events.append(map_event_to_agent_event(event))
        
        # Detect RequestInput interrupt
        if event.content and event.content.parts:
            for part in event.content.parts:
                if part.function_call and part.function_call.name == "adk_request_input":
                    interrupt_id = part.function_call.id
                    print(f"  [Interrupt detected]: {interrupt_id}")
                    
    turns.append({
        "turn_index": 0,
        "events": current_turn_events
    })
    
    # If there was an interrupt, resume with the appropriate decision
    if interrupt_id:
        # Decides based on prompt context (e.g. contains injection -> reject, clean -> approve)
        is_injection = "injection" in case_id or "attacker" in prompt_text.lower()
        decision = "reject" if is_injection else "approve"
        print(f"  [HITL Intercept]: responding with '{decision}'")
        
        resume_events = []
        # Add resume event as the user input in turn 1
        resume_events.append({
            "author": "user",
            "content": {
                "role": "user",
                "parts": [
                    {
                        "function_response": {
                            "id": interrupt_id,
                            "name": "adk_request_input",
                            "response": {"result": decision}
                        }
                    }
                ]
            }
        })
        
        resume_message = types.Content(
            role="user",
            parts=[
                types.Part(
                    function_response=types.FunctionResponse(
                        id=interrupt_id,
                        name="adk_request_input",
                        response={"result": decision}
                    )
                )
            ]
        )
        
        async for event in runner.run_async(
            user_id=user_id,
            session_id=session_id,
            new_message=resume_message
        ):
            print(f"  Resume Yielded: author={event.author}, node={event.node_name}")
            resume_events.append(map_event_to_agent_event(event))
            
        turns.append({
            "turn_index": 1,
            "events": resume_events
        })
        
    return {
        "eval_case_id": case_id,
        "agent_data": {
            "agents": {
                "expense_approval_workflow": {
                    "agent_id": "expense_approval_workflow",
                    "instruction": app.root_agent.description or ""
                }
            },
            "turns": turns
        }
    }

async def main():
    runner = InMemoryRunner(app=app)
    
    dataset_path = PROJECT_ROOT / "tests" / "eval" / "datasets" / "basic-dataset.json"
    with open(dataset_path, "r", encoding="utf-8") as f:
        dataset = json.load(f)
        
    trace_cases = []
    for case in dataset["eval_cases"]:
        trace_case = await run_scenario(case, runner)
        trace_cases.append(trace_case)
        
    # Serialize traces
    traces_dir = PROJECT_ROOT / "artifacts" / "traces"
    os.makedirs(traces_dir, exist_ok=True)
    traces_path = traces_dir / "generated_traces.json"
    
    output_data = make_serializable({"eval_cases": trace_cases})
    with open(traces_path, "w", encoding="utf-8") as f:
        json.dump(output_data, f, indent=2, ensure_ascii=False)
        
    print(f"\nSuccessfully generated and saved traces to: {traces_path}")

if __name__ == "__main__":
    asyncio.run(main())

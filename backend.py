from langgraph.graph import StateGraph, START, END
from typing import TypedDict, Annotated
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.messages.utils import count_tokens_approximately, trim_messages
from langchain_google_genai import ChatGoogleGenerativeAI
from dotenv import load_dotenv
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition
from langchain_tavily import TavilySearch
from langchain_core.tools import tool
import math
import requests
from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_community.vectorstores import FAISS
import os 
from typing import Any, Literal, Optional
import re
from datetime import date
from langgraph.types import interrupt, Command
from langchain_groq import ChatGroq


load_dotenv()


# Storage (SQLite locally, Postgres when DATABASE_URL is set) lives in db.py
import db
from db import FAISS_DB_PATH


# LLM 
# llm = ChatGoogleGenerativeAI(
#     model="gemini-2.5-flash",
#     temperature=0.7
# )

llm = ChatGroq(
    model="openai/gpt-oss-120b",
    max_tokens=1024,
    # Retry with backoff when Groq's per-minute token limit is hit (HTTP 429)
    max_retries=4,
)


# Token budget for each LLM call.
# Groq's free tier allows 8,000 tokens per minute (TPM) and counts the whole
# request: system prompt + tool definitions + history + max_tokens. We keep the
# history under HISTORY_TOKEN_BUDGET and cap each tool result, so a single call
# stays around 6k tokens. Raise these if you move to a higher Groq tier.
HISTORY_TOKEN_BUDGET = int(os.getenv("HISTORY_TOKEN_BUDGET", "4000"))
MAX_TOOL_RESULT_CHARS = int(os.getenv("MAX_TOOL_RESULT_CHARS", "6000"))


# Embeddings model
embeddings = GoogleGenerativeAIEmbeddings(model="gemini-embedding-001")



# With Postgres the FAISS index is stored as one row, because the container's
# disk does not survive on Vercel. Locally it stays in the faiss_db/ folder.
if db.USE_POSTGRES:
    db.execute(
        f"CREATE TABLE IF NOT EXISTS rag_index (id INTEGER PRIMARY KEY, data {db.BLOB} NOT NULL)"
    )

# Which PDF is currently indexed, so the model can be told it exists
db.execute(
    "CREATE TABLE IF NOT EXISTS rag_meta (id INTEGER PRIMARY KEY, filename TEXT NOT NULL, uploaded_at TEXT NOT NULL)"
)

_index_cache: dict[str, Any] = {}


def current_document() -> str | None:
    """Name of the uploaded PDF, or None if nothing has been uploaded."""
    row = db.execute("SELECT filename FROM rag_meta WHERE id = 1", fetch="one")
    if row:
        return row["filename"]
    # PDFs indexed before rag_meta existed (local faiss_db folder only)
    if not db.USE_POSTGRES and os.path.exists(FAISS_DB_PATH):
        return "an uploaded PDF"
    return None


def ingest_rag_document(file_path, filename: str | None = None):
    loader = PyPDFLoader(file_path)
    docs = loader.load()
    splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
    chunks = splitter.split_documents(docs)
    vector_store = FAISS.from_documents(chunks, embeddings)

    if db.USE_POSTGRES:
        db.execute(
            "INSERT INTO rag_index (id, data) VALUES (1, %s) "
            "ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data",
            (vector_store.serialize_to_bytes(),),
        )
    else:
        vector_store.save_local(FAISS_DB_PATH)
    _index_cache.clear()

    db.execute(
        "INSERT INTO rag_meta (id, filename, uploaded_at) VALUES (1, %s, %s) "
        "ON CONFLICT (id) DO UPDATE SET filename = EXCLUDED.filename, uploaded_at = EXCLUDED.uploaded_at",
        (filename or os.path.basename(file_path), date.today().isoformat()),
    )


def _load_vector_store():
    if "store" in _index_cache:
        return _index_cache["store"]

    if db.USE_POSTGRES:
        row = db.execute("SELECT data FROM rag_index WHERE id = 1", fetch="one")
        if not row:
            raise FileNotFoundError("No PDF has been uploaded yet.")
        vector_store = FAISS.deserialize_from_bytes(
            serialized=bytes(row["data"]),
            embeddings=embeddings,
            allow_dangerous_deserialization=True,
        )
    else:
        vector_store = FAISS.load_local(
            folder_path=FAISS_DB_PATH,
            embeddings=embeddings,
            allow_dangerous_deserialization=True,
        )

    # Cache only for the local folder: with Postgres another container may
    # replace the index, so it is reloaded on every lookup.
    if not db.USE_POSTGRES:
        _index_cache["store"] = vector_store
    return vector_store


def get_retriever():
    vector_store = _load_vector_store()

    retriever = vector_store.as_retriever(
        search_type="similarity",
        search_kwargs={"k": 4}
    )

    return retriever




# rag tool

@tool
def rag_tool(query: str) -> str:
    """
    Retrieve relevant information from the PDF document.

    Use this tool when the user asks factual or conceptual questions
    that may be answered using the stored PDF documents.

    Args:
        query: The question or search query used to retrieve PDF content.
    """
    try:
        retriever = get_retriever()
    except Exception:
        return "No PDF has been uploaded yet. Ask the user to upload a PDF first."
    documents = retriever.invoke(query)

    if not documents:
        return "No relevant information was found in the PDF."

    formatted_documents = []

    for index, document in enumerate(documents, start=1):
        source = document.metadata.get("source", "Unknown source")
        page = document.metadata.get("page", "Unknown page")

        formatted_documents.append(
            f"Document {index}\n"
            f"Source: {source}\n"
            f"Page: {page}\n"
            f"Content: {document.page_content}"
        )

    return "\n\n".join(formatted_documents)




# Tools

_tavily = TavilySearch(
    max_results=5,
    search_depth="advanced",
    # Tavily writes a short answer from the results: the model gets the facts
    # directly instead of re-searching when a snippet is cut off
    include_answer=True,
)

MAX_SEARCHES_PER_QUESTION = 3


# A small wrapper around Tavily. The stock TavilySearch tool exposes a dozen
# optional parameters whose schema costs ~1,600 tokens on *every* LLM call;
# this one keeps only what the model needs (~200 tokens) and returns compact
# results. It keeps the name `tavily_search` so older chats stay compatible.
@tool("tavily_search")
def web_search(
    query: str,
    topic: Literal["general", "news"] = "general",
    time_range: Optional[Literal["day", "week", "month", "year"]] = None,
) -> str:
    """
    Search the internet for current events, recent news, live scores, prices or facts you don't know.

    Args:
        query: What to search for. Be specific; include dates or names when relevant.
        topic: "news" for recent news, sports results and events; otherwise "general".
        time_range: Limit results to the past "day", "week", "month" or "year" when recency matters.
    """
    request: dict[str, Any] = {"query": query, "topic": topic}
    if time_range:
        request["time_range"] = time_range

    try:
        response = _tavily.invoke(request)
    except Exception as error:
        return f"Search failed: {error}"

    if isinstance(response, str):
        return response

    results = response.get("results", []) if isinstance(response, dict) else []
    answer = (response.get("answer") or "").strip() if isinstance(response, dict) else ""
    if not results and not answer:
        return "No search results found. Try a different query."

    parts = []
    if answer:
        parts.append(f"Summary: {answer}")
    for i, r in enumerate(results, start=1):
        content = re.sub(r"\s+", " ", r.get("content") or "").strip()[:700]
        parts.append(f"[{i}] {r.get('title', '')}\nURL: {r.get('url', '')}\n{content}")
    return "\n\n".join(parts)


@tool
def calculator(expression: str) -> str:
    """
    Useful for simple math calculations.
    Input should be a valid math expression.
    Example: 2 + 2, math.sqrt(16), 10 * 5
    """

    try:
        allowed = {
            "math": math,
            "abs": abs,
            "round": round,
            "min": min,
            "max": max,
            "sum": sum
        }

        result = eval(expression, {"__builtins__": {}}, allowed)
        return str(result)

    except Exception as e:
        return f"Calculation error: {str(e)}"




@tool
def get_stock_price(symbol: str) -> dict:
    """
    Fetch latest stock price for a given symbol (e.g. 'AAPL', 'TSLA') 
    using Alpha Vantage with API key in the URL.
    """
    api_key = os.getenv("ALPHAVANTAGE_API_KEY", "").strip()
    if not api_key:
        return {"error": "Stock API key is missing. Set the ALPHAVANTAGE_API_KEY environment variable."}

    r = requests.get(
        "https://www.alphavantage.co/query",
        params={"function": "GLOBAL_QUOTE", "symbol": symbol, "apikey": api_key},
        timeout=10,
    )
    return r.json()



@tool
def purchase_stock(symbol: str, quantity: int) -> dict:
    """
    Simulate purchasing a given quantity of a stock symbol.

    HUMAN-IN-THE-LOOP:
    Before confirming the purchase, this tool will interrupt
    and wait for a human decision ("yes" / anything else).
    """
    # This pauses the graph and returns control to the caller
    decision = interrupt(f"Approve buying {quantity} shares of {symbol}? (yes/no)")

    if isinstance(decision, str) and decision.lower() == "yes":
        return {
            "status": "success",
            "message": f"Purchase order placed for {quantity} shares of {symbol}.",
            "symbol": symbol,
            "quantity": quantity,
        }
    
    else:
        return {
            "status": "cancelled",
            "message": f"Purchase of {quantity} shares of {symbol} was declined by human.",
            "symbol": symbol,
            "quantity": quantity,
        }




@tool
def get_current_weather(location: str) -> str:
    """
    Get the current real-time weather for a given city or location.

    Args:
        location: City or location name, for example:
                  "Dhaka", "London, UK", or "New York, US".

    Returns:
        A formatted current weather report.
    """

    api_key = os.getenv("OPENWEATHER_API_KEY")

    if not api_key:
        return (
            "Weather API key is missing. "
            "Set the OPENWEATHER_API_KEY environment variable."
        )

    try:
        # Step 1: Convert the location name into latitude and longitude
        geocoding_url = "https://api.openweathermap.org/geo/1.0/direct"

        geocoding_params = {
            "q": location,
            "limit": 1,
            "appid": api_key,
        }

        geo_response = requests.get(
            geocoding_url,
            params=geocoding_params,
            timeout=10,
        )
        geo_response.raise_for_status()

        locations: list[dict[str, Any]] = geo_response.json()

        if not locations:
            return f"Could not find the location: {location}"

        latitude = locations[0]["lat"]
        longitude = locations[0]["lon"]
        resolved_name = locations[0].get("name", location)
        country = locations[0].get("country", "")
        state = locations[0].get("state", "")

        # Step 2: Get current weather using latitude and longitude
        weather_url = "https://api.openweathermap.org/data/2.5/weather"

        weather_params = {
            "lat": latitude,
            "lon": longitude,
            "appid": api_key,
            "units": "metric",
        }

        weather_response = requests.get(
            weather_url,
            params=weather_params,
            timeout=10,
        )
        weather_response.raise_for_status()

        weather_data = weather_response.json()

        temperature = weather_data["main"]["temp"]
        feels_like = weather_data["main"]["feels_like"]
        humidity = weather_data["main"]["humidity"]
        pressure = weather_data["main"]["pressure"]
        description = weather_data["weather"][0]["description"]
        wind_speed = weather_data.get("wind", {}).get("speed", "N/A")
        visibility_meters = weather_data.get("visibility")

        visibility_km = (
            round(visibility_meters / 1000, 1)
            if visibility_meters is not None
            else "N/A"
        )

        location_parts = [resolved_name]

        if state:
            location_parts.append(state)

        if country:
            location_parts.append(country)

        display_location = ", ".join(location_parts)

        return (
            f"Current weather in {display_location}:\n"
            f"- Condition: {description.title()}\n"
            f"- Temperature: {temperature}°C\n"
            f"- Feels like: {feels_like}°C\n"
            f"- Humidity: {humidity}%\n"
            f"- Pressure: {pressure} hPa\n"
            f"- Wind speed: {wind_speed} m/s\n"
            f"- Visibility: {visibility_km} km"
        )

    except requests.Timeout:
        return "The weather service request timed out. Please try again."

    except requests.HTTPError as error:
        status_code = error.response.status_code if error.response else "unknown"

        if status_code == 401:
            return "The OpenWeather API key is invalid or inactive."

        return f"Weather API returned an HTTP error: {status_code}"

    except requests.RequestException as error:
        return f"Could not connect to the weather service: {error}"

    except (KeyError, TypeError, ValueError) as error:
        return f"Unexpected weather API response: {error}"
    


# Make tool list
tools = [web_search, calculator, get_stock_price,get_current_weather, rag_tool, purchase_stock]

# Make the LLM tool-aware
llm_with_tools = llm.bind_tools(tools)




# State
class ChatState(TypedDict):

    messages: Annotated[list[BaseMessage], add_messages]



def fit_to_token_budget(messages: list[BaseMessage]) -> list[BaseMessage]:
    """
    Shrink the conversation sent to the LLM so the request fits the TPM limit.
    The full history stays in the checkpointer; only this call's copy is cut.
    """
    # 1. Cap long tool results (web pages, PDF chunks, API dumps)
    shortened = []
    for message in messages:
        if (
            isinstance(message, ToolMessage)
            and isinstance(message.content, str)
            and len(message.content) > MAX_TOOL_RESULT_CHARS
        ):
            message = message.model_copy(
                update={"content": message.content[:MAX_TOOL_RESULT_CHARS] + "\n…[truncated]"}
            )
        shortened.append(message)

    # 2. Keep the most recent messages that fit, starting at a user turn so
    #    tool calls and their results are never split apart
    trimmed = trim_messages(
        shortened,
        max_tokens=HISTORY_TOKEN_BUDGET,
        strategy="last",
        token_counter=count_tokens_approximately,
        start_on="human",
        allow_partial=False,
    )

    # 3. If the current turn alone is over budget, still send the whole turn
    if not trimmed:
        last_human = max(
            (i for i, m in enumerate(shortened) if isinstance(m, HumanMessage)),
            default=0,
        )
        trimmed = shortened[last_human:]

    return trimmed


def _document_notice() -> list[SystemMessage]:
    """Tell the model a PDF is available; the upload happens outside the chat."""
    try:
        document = current_document()
    except Exception:
        return []
    if not document:
        return []
    return [SystemMessage(content=(
        f"The user has uploaded a PDF: \"{document}\". For any question about a PDF, document, "
        "file, report or its contents, call `rag_tool` first. Never say that no PDF was uploaded."
    ))]


def _final_answer_prompt(messages: list[BaseMessage]) -> list[BaseMessage]:
    """
    The same conversation with tool calls flattened into plain text, so the
    model writes an answer instead of trying to call another tool.
    """
    flattened: list[BaseMessage] = []
    results: list[str] = []
    for message in messages:
        if isinstance(message, ToolMessage):
            results.append(f"[{message.name}] {message.content}")
        elif isinstance(message, AIMessage):
            if message.content:
                flattened.append(AIMessage(content=message.content))
        else:
            flattened.append(message)

    flattened.append(HumanMessage(content=(
        "Tool results gathered so far:\n\n" + "\n\n".join(results[-MAX_SEARCHES_PER_QUESTION:]) +
        "\n\nDo not search again. Answer my last question now using these results. "
        "If they don't contain the exact answer, say what you found and what is missing."
    )))
    return flattened


# Nodes 1
def chat_node(state: ChatState):
    """LLM node that can answer directly or call an appropriate tool."""

    system_message = SystemMessage(
        content=(
            "You are a helpful Agentic Chatbot with access to several tools.\n\n"

            "Tool usage instructions:\n"
            "- Use `rag_tool` for questions about the uploaded PDF or document. "
            "Always retrieve relevant document content before answering PDF-related questions.\n"
            "- Use `tavily_search` for current events, recent information, or information "
            "that requires an internet search.\n"
            "- Use `calculator` for mathematical calculations. Do not calculate complex "
            "expressions manually when the calculator is available.\n"
            "- Use `get_stock_price` when the user asks for the current price of a stock.\n"
            "- Use `purchase_stock` when the user wants to purchase a stock.\n"
            "- Use `get_current_weather` when the user asks about current weather for a location.\n\n"

            "For web searches: use topic \"news\" and a time_range for recent events or sports "
            "results, read the Summary first, and search at most twice per question.\n\n"
            "Answer general questions directly when no tool is required. "
            "Do not invent information from the uploaded document. "
            "If the user asks about a PDF but no document is available, ask them to upload a PDF. "
            "After receiving a tool result, provide a clear and helpful final answer. "
            "When citing web results, use Markdown links like [title](url)."
        )
    )

    history = fit_to_token_budget(state["messages"])
    messages = [
        system_message,
        SystemMessage(content=f"Today's date is {date.today():%A, %d %B %Y}."),
        *_document_notice(),
        *history,
    ]

    # Stop search loops: after enough searches for this question, answer
    # with what was found instead of searching again (each extra call resends
    # the whole context and can exhaust the provider's per-minute token limit)
    searches = 0
    for message in reversed(state["messages"]):
        if isinstance(message, HumanMessage):
            break
        if isinstance(message, ToolMessage) and message.name == "tavily_search":
            searches += 1

    if searches >= MAX_SEARCHES_PER_QUESTION:
        response = llm.invoke(_final_answer_prompt(messages))
    else:
        response = llm_with_tools.invoke(messages)

    return {"messages": [response]}




# Nodes 2 - tool node
tool_node = ToolNode(tools)



# Checkpointer
checkpoint = db.make_checkpointer()



# graph
graph = StateGraph(ChatState)

# add nodes
graph.add_node('chat_node', chat_node)
graph.add_node('tools', tool_node)

#add edges
graph.add_edge(START, 'chat_node')
graph.add_conditional_edges("chat_node",tools_condition)
graph.add_edge('tools', 'chat_node')

chatbot = graph.compile(checkpointer=checkpoint)



# Helper functions for Streamlit frontend
def get_all_threads():
    all_threads = set()
    for ckpt in checkpoint.list(None):
        all_threads.add(ckpt.config['configurable']['thread_id'])

    return list(all_threads)
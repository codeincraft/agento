# agento

**Live:** https://agento-three.vercel.app

Agentic chatbot built with LangGraph: web search, weather, stock prices, a calculator,
PDF Q&A (RAG), and stock purchases that wait for human approval.

- **Backend:** FastAPI (`server.py`) wrapping the LangGraph graph in `backend.py`
- **Frontend:** React + TypeScript (Vite) in `frontend/`
- **Chat names:** a new chat takes the name you type, otherwise the first sentence of your
  first message, otherwise a random name like "Curious Falcon". Rename or delete chats from the sidebar.

## Run locally

```bash
# 1. API (reads keys from .env)
pip install -r requirements.txt
uvicorn server:app --reload --port 8000

# 2. UI with hot reload, in another terminal (proxies /api to :8000)
cd frontend && npm install && npm run dev      # open http://localhost:5173
```

Or build the UI once (`cd frontend && npm run build`) and open http://localhost:8000. The API serves it.

## Run with Docker

```bash
docker build -t agentic-chatbot .
docker run -d -p 8000:8000 --env-file .env -v agento-data:/app/data --name agento agentic-chatbot
# open http://localhost:8000
```

Chats (`chatbot.db`) and the PDF index (`faiss_db`) are kept in the `agento-data` volume.
Note: `--env-file` needs `KEY=value` lines with no spaces around `=`.

## Deploy to Vercel (CI/CD with GitHub Actions)

Every push to `main` runs [.github/workflows/deploy.yml](.github/workflows/deploy.yml):

1. **Backend checks**: install `requirements.txt` and smoke-test the API
2. **Frontend build**: TypeScript type-check plus Vite build
3. **Docker image**: build the `Dockerfile`, start it, check it answers; push it to Docker Hub (optional)
4. **Deploy to Vercel**: Vercel builds the same `Dockerfile` and runs it as a container (Hobby plan)

Pull requests to `main` run steps 1 to 3 only.

Vercel containers are temporary: when the site has no traffic for about 5 minutes the container
shuts down and its disk is erased. So on Vercel, chats, chat names, approvals and the PDF index
are stored in **Postgres** (a free Neon database). Locally, without `DATABASE_URL`, the app keeps
using `chatbot.db` and `faiss_db/`.

### One-time setup

1. **Create the Vercel project** (on your machine, from this folder):
   ```bash
   npm i -g vercel
   vercel login
   vercel link            # creates .vercel/project.json with orgId and projectId
   ```
   `vercel.json` already sets the framework to **Container**.
2. **Add a free Postgres database**: Vercel dashboard → your project → **Storage** →
   **Create Database** → **Neon** (free plan) → connect it to the project.
   This adds `DATABASE_URL` to the project automatically.
3. **Add environment variables**: Vercel dashboard → project → **Settings** → **Environment Variables**
   (Production):

   | Name | Value |
   |---|---|
   | `PORT` | `8000` (required: Vercel sends traffic to port 80 unless this is set) |
   | `GROQ_API_KEY` | your Groq key |
   | `GOOGLE_API_KEY` | your Google key (PDF embeddings) |
   | `TAVILY_API_KEY` | your Tavily key |
   | `OPENWEATHER_API_KEY` | your OpenWeather key |
   | `ALPHAVANTAGE_API_KEY` | your Alpha Vantage key |
   | `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`, `LANGSMITH_ENDPOINT` | optional |

4. **Add GitHub secrets**: GitHub repo → **Settings** → **Secrets and variables** → **Actions**:

   | Secret | Where to get it |
   |---|---|
   | `VERCEL_TOKEN` | https://vercel.com/account/tokens → Create |
   | `VERCEL_ORG_ID` | `orgId` in `.vercel/project.json` |
   | `VERCEL_PROJECT_ID` | `projectId` in `.vercel/project.json` |
   | `DOCKER_USERNAME`, `DOCKER_PASSWORD` | optional: Docker Hub username and access token |

5. Push to `main`. The deployed URL appears in the workflow run summary.

### Vercel free-plan limits to know

- PDF uploads must be under **4.5 MB** (Vercel's request size limit).
- A reply can take at most **300 seconds**.
- The first request after the site has been idle is slower while the container starts.
- Hobby includes 4 hours of active CPU per month. If a Hobby team goes over its allowance,
  Vercel can pause its deployments.

---

# Agentic-Chatbot-APP-CICD-Deployment-with-Github-Actions-on-AWS

### Description: About the deployment

	1. Build docker image of the source code

	2. Push your docker image to docker hub

	3. Launch Your EC2 

	4. Pull Your image from docker hub in EC2

	5. Lauch your docker image in EC2

## 1. Login to AWS console.

## 2. Create IAM user for deployment

	#Policy:

	1. AmazonEC2FullAccess

	

## 3. Create EC2 machine (Ubuntu) 

## 4. Open EC2 and Install docker in EC2 Machine:
	
	
	#optinal

	sudo apt-get update -y

	sudo apt-get upgrade
	
	#Install Docker

	curl -fsSL https://get.docker.com -o get-docker.sh

	sudo sh get-docker.sh

	sudo usermod -aG docker ubuntu

	newgrp docker


### Note: Do the port mapping to this port:- 8000
	
# 5. Configure EC2 as self-hosted runner:

    setting>actions>runner>new self hosted runner> choose os> then run command one by one






# 6. How to add secret keys to GitHub Actions:


REGISTRY=docker.io

DOCKER_USERNAME=your-dockerhub-username

DOCKER_PASSWORD=your-dockerhub-access-token

IMAGE_NAME=agentic-chatbot

AWS_ACCESS_KEY_ID=your-aws-access-key

AWS_SECRET_ACCESS_KEY=your-aws-secret-key

AWS_REGION=us-east-1

OPENAI_API_KEY=your-openai-api-key

TAVILY_API_KEY=your-tavily-api-key

OPENWEATHER_API_KEY=your-openweather-api-key

GOOGLE_API_KEY=your-google-api-key

LANGSMITH_TRACING=true

LANGSMITH_ENDPOINT=https://api.smith.langchain.com

LANGSMITH_API_KEY=your-langsmith-api-key

LANGSMITH_PROJECT=agentic-chatbot-project
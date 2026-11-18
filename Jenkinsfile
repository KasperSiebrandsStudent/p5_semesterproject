// The whole pipeline in Docker, one stage per step. Tick the steps to run under "Build with Parameters".
// A new commit on main (checked every 5 minutes) runs with the defaults: code test, host UI and run test.
// Scheduled database updates use the configured cap. Build parameters can rebuild that capped set or fetch all.
// The chat is on http://172.24.198.44:8766

// How often the database is updated from 3Cat and ARD (Jenkins cron, Danish time).
// 'H 4 * * *' is every night at about 4, 'H 4 * * 1' every Monday, '' never (only the Database step).
def UPDATE_DATABASE = 'H 4 * * *'

pipeline {
    agent none
    triggers {
        pollSCM('H/5 * * * *')
        cron(UPDATE_DATABASE ? "TZ=Europe/Copenhagen\n${UPDATE_DATABASE}" : '')
    }
    parameters {
        booleanParam(name: 'CODE_TEST', defaultValue: true, description: 'Run the unit tests in the container')
        booleanParam(name: 'LOAD_MODELS', defaultValue: false, description: 'Start Ollama on GPU Worker 3 and pull the models')
        booleanParam(name: 'DATABASE', defaultValue: false, description: 'Update the database with the new programmes of 3Cat and ARD')
        booleanParam(name: 'ALL_PROGRAMMES', defaultValue: false, description: 'With DATABASE: fetch the whole catalogues (can take hours)')
        booleanParam(name: 'RESET_DATABASE', defaultValue: false, description: 'With DATABASE: clear the current catalogue and rebuild using config/psm.yaml limits; overrides ALL_PROGRAMMES')
        booleanParam(name: 'HOST_UI', defaultValue: true, description: 'Start the chat with this commit')
        booleanParam(name: 'RUN_TEST', defaultValue: true, description: 'Ask the running chat two questions')
    }
    options {
        disableConcurrentBuilds()
        timestamps()
        timeout(time: 12, unit: 'HOURS')
        buildDiscarder(logRotator(numToKeepStr: '20'))
    }
    environment {
        IMAGE = "ebu-chat-ui:${env.BUILD_NUMBER}"
        PORT = '8766'
        VOLUMES = '-v ebu-chat-qdrant:/app/data/qdrant -v ebu-chat-indexes:/app/data/indexes'
    }
    stages {
        stage('Build image') {
            agent { label 'GPU Worker 2' }
            steps {
                sh 'docker build -f deploy/ui/Dockerfile -t $IMAGE -t ebu-chat-ui:latest .'
            }
        }
        stage('Code test') {
            when { expression { params.CODE_TEST } }
            agent { label 'GPU Worker 2' }
            steps {
                sh 'docker run --rm $IMAGE python -m pytest -q tests/test_chat_demo.py tests/test_chat_pipeline.py tests/test_psm_data.py'
            }
        }
        stage('Load models') {
            when { anyOf { expression { params.LOAD_MODELS }; expression { params.HOST_UI } } }
            agent { label 'GPU Worker 3' }
            steps {
                // Reuse a healthy container so loaded models stay warm. Recreate
                // containers whose GPU devices are stale or were not injected.
                sh '''
                    if docker inspect ebu-ollama >/dev/null 2>&1; then
                        docker start ebu-ollama >/dev/null 2>&1 || true
                        if ! docker exec ebu-ollama nvidia-smi >/dev/null 2>&1; then
                            echo 'Ollama container cannot access NVIDIA GPU; recreating it.'
                            docker rm -f ebu-ollama
                        fi
                    fi
                    if ! docker inspect ebu-ollama >/dev/null 2>&1; then
                        docker run -d --name ebu-ollama --restart unless-stopped --gpus all \
                            -p 11434:11434 -v ebu-ollama-models:/root/.ollama -e OLLAMA_CONTEXT_LENGTH=131072 ollama/ollama
                    fi
                    timeout 60 sh -c 'until curl -sf http://127.0.0.1:11434/api/tags >/dev/null; do sleep 1; done'
                    if [ "$LOAD_MODELS" = 'true' ]; then
                        for model in gpt-oss:20b functiongemma:latest bge-m3; do docker exec ebu-ollama ollama pull $model; done
                        docker exec ebu-ollama ollama list
                    fi
                    # The fine-tuned router runs in the separate CUDA Transformers
                    # service and is loaded by python -m finetune.sync.
                    echo 'Fine-tuned FunctionGemma is served by the CUDA Transformers service.'
                '''
            }
        }
        stage('FunctionGemma CUDA service') {
            when { anyOf { expression { params.LOAD_MODELS }; expression { params.HOST_UI } } }
            agent { label 'GPU Worker 3' }
            steps {
                // Run the merged HF checkpoint with its original tokenizer. The
                // Ollama volume supplies uploaded blobs; a separate volume keeps
                // the reconstructed checkpoint across container restarts.
                sh '''
                    docker build -f deploy/functiongemma/Dockerfile -t ebu-functiongemma-router:latest .
                    docker rm -f ebu-functiongemma-router 2>/dev/null || true
                    docker run -d --name ebu-functiongemma-router --restart unless-stopped --gpus all \
                        -p 11435:11435 \
                        -v ebu-ollama-models:/ollama-models:ro \
                        -v ebu-functiongemma-models:/models \
                        -e OLLAMA_BLOB_DIR=/ollama-models/models/blobs \
                        -e FUNCTIONGEMMA_MODEL_STORE=/models \
                        ebu-functiongemma-router:latest
                    timeout 120 sh -c 'until curl -sf http://127.0.0.1:11435/health >/dev/null; do sleep 1; done'
                    docker exec ebu-functiongemma-router python -c 'import torch; assert torch.cuda.is_available(), "CUDA unavailable in FunctionGemma service"; print(torch.cuda.get_device_name(0))'
                '''
            }
        }
        stage('Database') {
            when { anyOf { expression { params.DATABASE }; triggeredBy 'TimerTrigger' } }
            agent { label 'GPU Worker 2' }
            steps {
                script {
                    env.SIZE = params.ALL_PROGRAMMES && !params.RESET_DATABASE ? '--unlimited' : ''
                    env.RESET = params.RESET_DATABASE ? '--fresh' : ''
                }
                sh 'docker run --rm --network host $VOLUMES $IMAGE python -m data.psm.build_database $SIZE $RESET'
                // the chat loads the new records and their vectors when it starts again
                sh 'docker restart ebu-chat-ui 2>/dev/null || true'
            }
        }
        stage('Host UI') {
            when { expression { params.HOST_UI } }
            agent { label 'GPU Worker 2' }
            steps {
                sh '''
                    # the first time there is no database yet, so a small one is built
                    docker run --rm $VOLUMES $IMAGE test -d data/qdrant/collection/programmes \
                        || docker run --rm --network host $VOLUMES $IMAGE python -m data.psm.build_database
                    docker rm -f ebu-chat-ui 2>/dev/null || true
                    docker run -d --name ebu-chat-ui --restart unless-stopped --network host $VOLUMES \
                        $IMAGE python -m ui.server --host 0.0.0.0 --port $PORT
                    echo "Chat: http://172.24.198.44:$PORT"
                '''
            }
        }
        stage('Run test') {
            when { expression { params.RUN_TEST } }
            agent { label 'GPU Worker 2' }
            steps {
                sh 'docker run --rm --network host $IMAGE python -m eval.smoke --url http://127.0.0.1:$PORT'
            }
        }
    }
    post {
        success {
            node('GPU Worker 2') {
                // keep the running image and the one before it
                sh 'docker image ls ebu-chat-ui --format "{{.Tag}}" | grep -v latest | sort -n | head -n -2 | xargs -r -I{} docker rmi ebu-chat-ui:{} || true'
            }
        }
    }
}

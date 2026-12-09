// The whole pipeline in Docker, one stage per step. Tick the steps to run under "Build with Parameters".
// Automatic builds run with the defaults once there is no active benchmark.
// The chat is on http://172.24.198.44:8766

pipeline {
    agent none
    triggers {
        pollSCM('H/5 * * * *')
        cron('H H/6 * * *')
    }
    parameters {
        booleanParam(name: 'CODE_TEST', defaultValue: true, description: 'Run the unit tests in the container')
        booleanParam(name: 'LOAD_MODELS', defaultValue: false, description: 'Start Ollama on GPU Worker 3 and pull the models')
        choice(name: 'OLLAMA_NUM_PARALLEL', choices: ['2', '4'], description: 'Maximum parallel requests per Ollama model')
        choice(name: 'OLLAMA_CONTEXT_LENGTH', choices: ['16384', '32768', '131072'], description: 'Default Ollama context tokens per request')
        booleanParam(name: 'FREEZE_CATALOGUE', defaultValue: true, description: 'Preserve the catalogue and running UI during benchmarks. Clear to allow database updates and UI replacement for this build.')
        booleanParam(name: 'DATABASE', defaultValue: false, description: 'Update the database with the new programmes of 3Cat and ARD')
        choice(name: 'DATABASE_SOURCE', choices: ['all', '3cat', 'ard', 'zdf'], description: 'Broadcaster to update when DATABASE is selected')
        booleanParam(name: 'RESET_DATABASE', defaultValue: false, description: 'With DATABASE: clear the current catalogue and rebuild using config/psm.yaml limits')
        booleanParam(name: 'HOST_UI', defaultValue: true, description: 'Start the chat with this commit')
        booleanParam(name: 'RUN_TEST', defaultValue: true, description: 'Ask the running chat two questions')
        string(name: 'GEMINI_BASELINE', defaultValue: '', trim: true,
               description: 'Completed suite folder to extend with Gemini (e.g. v020_20261201-0838). Runs the replay only.')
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
        BENCHMARK_VOLUME = '-v ebu-chat-benchmarks:/app/eval/benchmark_runs'
    }
    stages {
        stage('Check active benchmark') {
            when {
                beforeAgent true
                allOf {
                    expression { params.FREEZE_CATALOGUE }
                    anyOf {
                        triggeredBy 'SCMTrigger'
                        triggeredBy 'TimerTrigger'
                    }
                }
            }
            options { skipDefaultCheckout() }
            agent { label 'GPU Worker 2' }
            steps {
                script {
                    def benchmark = sh(returnStdout: true, script: '''
                        running_ui=$(docker ps --filter 'name=^/ebu-chat-ui$' --format '{{.Names}}')
                        if [ "$running_ui" = 'ebu-chat-ui' ]; then
                            docker exec ebu-chat-ui python -c "from eval.benchmark.freeze import lock_holder; from ui.benchmark_api import _running; run = lock_holder() or _running() or {}; print(run.get('run') or run.get('name') or '')"
                        fi
                    ''').trim()
                    if (benchmark) {
                        echo "Skipping automatic build while benchmark ${benchmark} is active."
                        env.SKIP_AUTOMATIC_BUILD = 'true'
                        currentBuild.result = 'NOT_BUILT'
                    }
                }
            }
        }
        stage('Build image') {
            when {
                beforeAgent true
                expression { env.SKIP_AUTOMATIC_BUILD != 'true' }
            }
            agent { label 'GPU Worker 2' }
            steps {
                sh 'docker build --build-arg EBU_GIT_COMMIT="$(git rev-parse HEAD)" -f deploy/ui/Dockerfile -t $IMAGE -t ebu-chat-ui:latest .'
            }
        }
        stage('Code test') {
            when {
                beforeAgent true
                expression { env.SKIP_AUTOMATIC_BUILD != 'true' && params.CODE_TEST }
            }
            agent { label 'GPU Worker 2' }
            steps {
                sh 'docker run --rm $IMAGE python -m pytest -q tests/test_chat_demo.py tests/test_chat_pipeline.py tests/test_psm_data.py tests/test_finetune.py tests/test_daily_benchmark_cases.py tests/test_benchmark_validation.py tests/test_model_output_errors.py tests/test_ollama_gpu.py tests/test_gemini_benchmark.py'
            }
        }
        stage('Plan Gemini benchmark replay') {
            when {
                beforeAgent true
                expression { params.GEMINI_BASELINE }
            }
            agent { label 'GPU Worker 2' }
            steps {
                script {
                    if (!(params.GEMINI_BASELINE ==~ /v\d{3,}_[\w.-]{1,60}/)) {
                        error('Enter a completed benchmark folder name such as v020_20261201-0838.')
                    }
                }
                sh '''
                    docker exec ebu-chat-ui python -c "from eval.benchmark.freeze import lock_holder; from ui.benchmark_api import _running; assert not (lock_holder() or _running()), 'Another benchmark is running.'"
                    docker run --rm --volumes-from ebu-chat-ui "$IMAGE" \
                        python -m eval.benchmark.suite --gemini-against "eval/benchmark_runs/$GEMINI_BASELINE" --plan
                '''
            }
        }
        stage('Load models') {
            when {
                beforeAgent true
                expression { env.SKIP_AUTOMATIC_BUILD != 'true' && (params.GEMINI_BASELINE || params.LOAD_MODELS || params.HOST_UI) }
            }
            agent { label 'GPU Worker 3' }
            steps {
                // Reuse a healthy container so loaded models stay warm. Recreate
                // containers whose GPU devices are stale or were not injected.
                sh '''
                    if docker inspect ebu-ollama >/dev/null 2>&1; then
                        docker start ebu-ollama >/dev/null 2>&1 || true
                        if ! docker exec ebu-ollama nvidia-smi >/dev/null 2>&1; then
                            if [ "$FREEZE_CATALOGUE" = 'true' ]; then
                                echo 'Ollama has no GPU access. Clear FREEZE_CATALOGUE to allow recreation.'
                                exit 1
                            fi
                            echo 'Ollama container cannot access NVIDIA GPU; recreating it.'
                            docker rm -f ebu-ollama
                        else
                            ollama_settings=$(docker inspect ebu-ollama --format '{{range .Config.Env}}{{println .}}{{end}}')
                            if ! printf '%s\\n' "$ollama_settings" | grep -Fxq "OLLAMA_NUM_PARALLEL=$OLLAMA_NUM_PARALLEL" ||
                               ! printf '%s\\n' "$ollama_settings" | grep -Fxq "OLLAMA_CONTEXT_LENGTH=$OLLAMA_CONTEXT_LENGTH"; then
                                if [ "$FREEZE_CATALOGUE" = 'true' ]; then
                                    echo "Ollama settings update deferred while FREEZE_CATALOGUE is enabled (requested parallel=$OLLAMA_NUM_PARALLEL, context=$OLLAMA_CONTEXT_LENGTH)."
                                else
                                    echo "Recreating Ollama with parallel=$OLLAMA_NUM_PARALLEL, context=$OLLAMA_CONTEXT_LENGTH."
                                    docker rm -f ebu-ollama
                                fi
                            fi
                        fi
                    fi
                    if ! docker inspect ebu-ollama >/dev/null 2>&1; then
                        docker run -d --name ebu-ollama --restart unless-stopped --gpus all \
                            -p 11434:11434 -v ebu-ollama-models:/root/.ollama \
                            -e "OLLAMA_CONTEXT_LENGTH=$OLLAMA_CONTEXT_LENGTH" -e "OLLAMA_NUM_PARALLEL=$OLLAMA_NUM_PARALLEL" ollama/ollama
                    fi
                    timeout 60 sh -c 'until curl -sf http://127.0.0.1:11434/api/tags >/dev/null; do sleep 1; done'
                    if [ -n "$GEMINI_BASELINE" ]; then
                        for model in gpt-oss:20b bge-m3; do
                            docker exec ebu-ollama ollama show "$model" >/dev/null 2>&1 ||
                                docker exec ebu-ollama ollama pull "$model"
                        done
                        python3 -m models.ollama_gpu --probe --embed bge-m3 http://127.0.0.1:11434 gpt-oss:20b
                        exit 0
                    fi
                    if [ "$LOAD_MODELS" = 'true' ]; then
                        for model in gpt-oss:20b functiongemma:latest bge-m3; do docker exec ebu-ollama ollama pull $model; done
                        docker exec ebu-ollama ollama list
                    fi
                    if [ "$FREEZE_CATALOGUE" = 'true' ]; then
                        python3 -m models.ollama_gpu http://127.0.0.1:11434 \
                            gpt-oss:20b gemma4:e4b functiongemma-p5 functiongemma bge-m3
                    else
                        python3 -m models.ollama_gpu --probe http://127.0.0.1:11434 gpt-oss:20b
                    fi
                    # the trained router is not pulled: python -m finetune.sync uploads it to
                    # this server, and it stays in the ebu-ollama-models volume
                    if docker exec ebu-ollama ollama list | grep -q '^functiongemma-p5'; then
                        echo 'Trained router functiongemma-p5 is on the server.'
                    else
                        echo 'WARNING: functiongemma-p5 is not on the server; the chat routes with the untrained functiongemma. Run python -m finetune.sync.'
                    fi
                '''
            }
        }
        stage('Gemini benchmark replay') {
            when {
                beforeAgent true
                expression { params.GEMINI_BASELINE }
            }
            agent { label 'GPU Worker 2' }
            steps {
                sh '''
                    docker exec ebu-chat-ui python -c "from eval.benchmark.freeze import lock_holder; from ui.benchmark_api import _running; assert not (lock_holder() or _running()), 'Another benchmark is running.'"
                '''
                withCredentials([string(credentialsId: 'gemini-api-key', variable: 'GEMINI_API_KEY')]) {
                    sh '''
                        set +x
                        printf '%s\\n' "$GEMINI_API_KEY" | docker run --rm -i \
                            --pid=container:ebu-chat-ui --network host \
                            --volumes-from ebu-chat-ui "$IMAGE" \
                            sh -ec 'IFS= read -r GEMINI_API_KEY
                                export GEMINI_API_KEY
                                exec python -m eval.benchmark.suite --gemini-against "$1"' \
                            sh "eval/benchmark_runs/$GEMINI_BASELINE"
                    '''
                }
            }
        }
        stage('Database') {
            when {
                beforeAgent true
                expression { !params.GEMINI_BASELINE && !params.FREEZE_CATALOGUE && (params.DATABASE || currentBuild.getBuildCauses('hudson.triggers.TimerTrigger$TimerTriggerCause').size() > 0) }
            }
            agent { label 'GPU Worker 2' }
            steps {
                script {
                    env.RESET = params.RESET_DATABASE ? '--fresh' : ''
                    if (!(params.DATABASE_SOURCE in ['all', '3cat', 'ard', 'zdf'])) { error('Invalid database source') }
                    // Timer builds always refresh every source.
                    env.DB_SOURCE = (currentBuild.getBuildCauses('hudson.triggers.TimerTrigger$TimerTriggerCause').size() > 0 || params.DATABASE_SOURCE == 'all') ? '' : "--source ${params.DATABASE_SOURCE}"
                }
                sh 'docker run --rm --network host $VOLUMES $IMAGE python -m data.psm.build_database $RESET $DB_SOURCE'
                // the chat loads the new records and their vectors when it starts again
                sh 'docker restart ebu-chat-ui 2>/dev/null || true'
            }
        }
        stage('Host UI') {
            when {
                beforeAgent true
                expression { !params.GEMINI_BASELINE && env.SKIP_AUTOMATIC_BUILD != 'true' && params.HOST_UI }
            }
            agent { label 'GPU Worker 2' }
            steps {
                sh '''
                    if [ "$FREEZE_CATALOGUE" = 'true' ] && docker inspect ebu-chat-ui >/dev/null 2>&1; then
                        echo 'Keeping the existing UI container while FREEZE_CATALOGUE is enabled.'
                        exit 0
                    fi
                    # the first time there is no database yet, so a small one is built
                    docker run --rm $VOLUMES $IMAGE test -d data/qdrant/collection/programmes \
                        || docker run --rm --network host $VOLUMES $IMAGE python -m data.psm.build_database
                    docker rm -f ebu-chat-ui 2>/dev/null || true
                    docker run -d --name ebu-chat-ui --restart unless-stopped --network host $VOLUMES $BENCHMARK_VOLUME \
                        $IMAGE python -m ui.server --host 0.0.0.0 --port $PORT
                    echo "Chat: http://172.24.198.44:$PORT"
                '''
            }
        }
        stage('Run test') {
            when {
                beforeAgent true
                expression { !params.GEMINI_BASELINE && env.SKIP_AUTOMATIC_BUILD != 'true' && params.RUN_TEST }
            }
            agent { label 'GPU Worker 2' }
            steps {
                sh 'docker run --rm --network host $IMAGE python -m eval.smoke --url http://127.0.0.1:$PORT'
            }
            post {
                failure {
                    sh "docker logs --tail 200 ebu-chat-ui 2>&1 | grep -F 'The question failed:' || true"
                }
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

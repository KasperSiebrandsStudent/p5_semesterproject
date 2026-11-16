// Watches main: every new commit is tested, built into a container and started on Worker 2.
// The chat is then on http://172.24.198.44:8766
pipeline {
    agent { label 'GPU Worker 2' }
    triggers {
        pollSCM('H/5 * * * *')
    }
    options {
        disableConcurrentBuilds()
        timestamps()
        timeout(time: 30, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '14'))
    }
    environment {
        PORT = '8766'
    }
    stages {
        stage('Test') {
            steps {
                sh 'python3 -m venv .venv-ui'
                sh '.venv-ui/bin/python -m pip install -r requirements.txt'
                sh '.venv-ui/bin/python -m pytest -q tests/test_chat_demo.py tests/test_chat_pipeline.py tests/test_psm_data.py'
            }
        }
        stage('Build') {
            steps {
                sh 'docker build -f deploy/ui/Dockerfile -t ebu-chat-ui:$BUILD_NUMBER -t ebu-chat-ui:latest .'
            }
        }
        stage('Start') {
            steps {
                // the database (Jenkinsfile.database) and the indexes are kept in volumes
                sh '''
                    # the first time there is no database yet, so a small one is built
                    docker run --rm -v ebu-chat-qdrant:/app/data/qdrant ebu-chat-ui:$BUILD_NUMBER \
                        test -d data/qdrant/collection/programmes || docker run --rm --network host \
                        -v ebu-chat-qdrant:/app/data/qdrant ebu-chat-ui:$BUILD_NUMBER python -m data.psm.build_database
                    docker rm -f ebu-chat-ui 2>/dev/null || true
                    docker run -d --name ebu-chat-ui --restart unless-stopped --network host \
                        -v ebu-chat-qdrant:/app/data/qdrant \
                        -v ebu-chat-indexes:/app/data/indexes \
                        ebu-chat-ui:$BUILD_NUMBER \
                        python -m ui.server --host 0.0.0.0 --port $PORT
                    echo "Chat: http://172.24.198.44:$PORT (it answers when the indexes and models are loaded)"
                '''
            }
        }
    }
    post {
        success {
            // keep the running image and the one before it
            sh 'docker image ls ebu-chat-ui --format "{{.Tag}}" | sort -n | grep -v latest | head -n -2 | xargs -r -I{} docker rmi ebu-chat-ui:{} || true'
        }
    }
}

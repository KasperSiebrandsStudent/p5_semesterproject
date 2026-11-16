pipeline {
    agent any

    stages {
        stage('Test') {
            steps {
                echo '🎉 Jenkins successfully pulled the repository from GitHub!'
                echo "Build number: ${env.BUILD_NUMBER}"
                echo "Branch: ${env.BRANCH_NAME}"
            }
        }
    }

    post {
        success {
            echo '✅ Test pipeline completed successfully!'
        }
        failure {
            echo '❌ Test pipeline failed..'
        }
    }
}
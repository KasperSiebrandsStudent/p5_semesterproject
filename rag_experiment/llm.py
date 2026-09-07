from ollama import chat
from ollama import ChatResponse


def load_model():
    response: ChatResponse = chat(model='gemma4:2b', messages=[
        {
            'role': 'user',
            'content': 'answer short and precise',
        },
    ])
    return response


if __name__ == "__main__":
    response = load_model()
    print(response.message.content)

    user_input = input("Enter your question: ")
    response: ChatResponse = chat(model='gemma4', messages=[
        {
            'role': 'user',
            'content': user_input,
        },
    ])
    print(response['message']['content'])
    # or access fields directly from the response object

    print(response.message.content)

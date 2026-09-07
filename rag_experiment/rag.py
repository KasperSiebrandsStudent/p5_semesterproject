# import libraries
from dataset import download_dataset
import time


def experiment_1(df):
    print("experiment 1 now running")


def experiment_2(df):
    print("experiment 2 now running")

def experiment_3(df):
    print("experiment 3 now running")


def experiment_4(df):
    print("experiment 4 now running")















if __name__ == "__main__":
    
    # init dataset
    df = download_dataset()
    print(df.head())

    experiment_choice = input("choose experiment to run")

    if experiment_choice == "ex1":
        print("running rag experiment ex1 ")
        experiment_1(df)

    elif experiment_choice == "ex2":
        print("running rag experiment ex2 ")
        experiment_2(df)

    elif experiment_choice == "ex3":
        print("running rag experiment ex3 ")
        experiment_3(df)

    elif experiment_choice == "ex4":
        print("running rag experiment ex4 ")
        experiment_4(df)

# libaries



# from other files
from llm import ask_llm



# helpers


# create sql database
def create_db():
    # code to create a new database
    pass


# functions

# profile creation in db
def create_profile(profile_data):
    # code to create a new profile in the database
    pass

# insert information into profile

def insert_profile_information(profile_data):
    # code to insert profile data into the database
    pass



# weigh profile (0.6 times rag search 0.4) for final result to llm
def weigh_profile(profile_data, rag_results):
    # code to weigh profile and rag results
    weighted_profile = {}
    for key in profile_data:
        weighted_profile[key] = 0.6 * profile_data[key] + 0.4 * rag_results.get(key, 0)
    return weighted_profile


# main loop


if __name__ == "__main__":
    print('running experiment 5')


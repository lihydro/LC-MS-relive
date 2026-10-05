from datetime import datetime
#formatted_time = datetime.now().strftime('%H:%M:%S')
#print(formatted_time) # 输出示例: 2022-09-20 10:27:21
def get_week():
    current_date = datetime.now()
    week_number = current_date.isocalendar()[1]
    print(week_number)

if __name__ == "__main__":
    get_week()
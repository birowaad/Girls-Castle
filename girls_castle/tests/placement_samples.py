"""Written answers at known levels, to check the placement scoring after any change to it.

All of them were written for this file: never put a member's own words here. "reader" is what the site's open model
(Gemma 4) gave for vocabulary, grammar and coherence with analyse.PROMPT; tools/placement_check.py asks it again."""
SAMPLES = [
    {"name": "A2 short sentences", "level": "A2", "repeats": 2, "reader": (2, 2, 2), "talks": [
        ("question", 38,
         "I am a teacher and I live in Riyadh. I like cooking and reading. I have two sisters and one brother."),
        ("picture", 42,
         "I see three woman. She is cook food and there is big pot. They wearing black. The place is small. "
         "They are happy."),
        ("talk", 45,
         "I like study with my friends because it is fun and they help me. Alone is boring. My friend she is "
         "very good in English."),
    ]},
    {"name": "A2-B1 border: the kinder level", "level": "B1", "repeats": 2, "reader": (2, 2, 3), "talks": [
        ("question", 42,
         "My favorite food is kabsa. My mother cook it every Friday. It is rice with chicken and it is very "
         "delicious. I eat it with salad and yogurt."),
        ("picture", 44,
         "In this picture I can see a market. There is many fruits and vegetables. One woman walk with her "
         "child. The people is buying food. I like this place because it is clean."),
        ("talk", 50,
         "One day I will never forget is my graduation. I was very happy and my family come to the party. We "
         "eat cake and take many photo. After that we go to restaurant."),
    ]},
    {"name": "B1", "level": "B1", "repeats": 3, "reader": (3, 3, 4), "talks": [
        ("question", 45,
         "In my free time I like to watch movies and sometimes I read. I usually watch with my sister because "
         "we like the same things. I also like to cook new recipes, but I don't have much time because I work "
         "every day until five."),
        ("picture", 45,
         "In this picture I can see three girls in the kitchen. They are cooking together and one of them is "
         "smiling to the camera. I think they work in a restaurant because they are wearing the same clothes. "
         "The kitchen is small but it looks clean."),
        ("talk", 58,
         "In my opinion it is better to study with friends, because when I am alone I get bored. For example "
         "last year I studied for an exam with my friend and she explained the difficult parts, so I passed. "
         "But sometimes we talk too much and we don't finish."),
    ]},
    {"name": "B1 fast, many mistakes", "level": "B1", "repeats": 3, "reader": (3, 2.5, 3), "talks": [
        ("question", 45,
         "So in my free time I like to go outside with my friends and we go to the mall and we drinking coffee "
         "and we talk about everything and also I like to watching series, the Turkish series, because it have "
         "a good story and I like the actor and I don't like to stay in home a lot because it make me bored "
         "and sometimes I sleep, I sleep a lot actually."),
        ("picture", 45,
         "Okay I see the people in the park and they sitting on the grass and they have food and maybe they "
         "are family or friends and there is two people they ride the bicycle and the weather is very nice and "
         "there is many trees and I like this place because it is green and quiet and I want to go there with "
         "my family and my friends."),
        ("talk", 50,
         "I think the phone is good and bad because it make the people close like my brother he live in "
         "another country and I talk with him every day but also the people sit together and everyone he is "
         "looking to his phone and they don't talk and this is bad for the family and for the children, so we "
         "should use it but not a lot."),
    ]},
    {"name": "B1 fast, repeating herself", "level": "B1", "repeats": 3, "reader": (2, 2, 3), "talks": [
        ("question", 45,
         "I like coffee, I really like coffee, coffee is very good. I drink coffee in the morning, I drink "
         "coffee in the evening. You know, coffee is good for me, it is very very good. And I like tea, tea is "
         "good also. I like it so much, you know, so much, and my friends like coffee also, we like coffee, we "
         "drink it together."),
        ("picture", 45,
         "Okay, I see people, a lot of people, and I see food, a lot of food. The food is good, I think the "
         "food is good. The people are happy, they are happy because the food is good. You know, it is a nice "
         "place, a very nice place, and I like it, I like this place, it is nice."),
    ]},
    {"name": "B2", "level": "B2", "repeats": 3, "reader": (4, 4, 4), "talks": [
        ("question", 45,
         "I work as a nurse in a small hospital, so my days are quite busy. I usually start at seven, and by "
         "the time I get home I'm tired, but I still try to spend an hour reading or learning something new. "
         "What I enjoy most is meeting my friends at the weekend, because we've known each other since school."),
        ("picture", 45,
         "The picture shows a flower stall on a street, probably in Europe because of the buildings. There are "
         "two customers, and one of them is bending down to look at the flowers more closely. It seems to be a "
         "sunny day. I think it would be a nice place to stop if you were walking home."),
        ("talk", 60,
         "I think it depends on the job. If you need to concentrate, working from home is better because "
         "nobody interrupts you. On the other hand, you can feel lonely, and it's harder to learn from your "
         "colleagues. When I worked from home for three months, I missed talking to people, so I would choose "
         "two days at home and three in the office."),
    ]},
    {"name": "B2 slower", "level": "B2", "repeats": 3, "reader": (4, 4, 4), "talks": [
        ("question", 45,
         "Well, I live in Khartoum, it's a big city on the Nile. What I like about it is that people are "
         "friendly, and you can always find someone to help you. However, the traffic is terrible, and it has "
         "become more expensive recently."),
        ("picture", 45,
         "I can see a woman who is selling food at a market. She is wearing a blue headscarf and she seems to "
         "be filling a cup with something, maybe spices. The bowls look traditional, and I guess this is "
         "somewhere in Africa."),
        ("talk", 58,
         "Recently I learned how to edit videos. I had to do it for my work, and at first I found it really "
         "difficult, but I watched some lessons and practised every day. Now I can make a short video in one "
         "hour. It was useful because my manager gave me more interesting projects."),
    ]},
    {"name": "C1", "level": "C1", "repeats": 4, "reader": (5, 5, 5), "talks": [
        ("question", 45,
         "Well, I'm an architect by training, although these days I spend most of my time managing people "
         "rather than designing anything, which I have mixed feelings about. What keeps me sane is hiking, "
         "honestly. There's something about being out of reach for a few hours that puts everything back into "
         "perspective, and I tend to come up with my best ideas halfway up a hill."),
        ("picture", 45,
         "So this looks like an indoor market, the kind you'd find in southern Europe. There's fruit piled up "
         "on either side, and what caught my eye is the woman with the little kid, who seems far more "
         "interested in the oranges than in going home. It's busy but not chaotic, and I'd imagine it smells "
         "amazing in there."),
        ("talk", 60,
         "I'd say it cuts both ways. On the one hand, I'd have completely lost touch with half my family if it "
         "weren't for the group chat, so I can't pretend it's all bad. That said, being in contact isn't the "
         "same as being close. We've got into the habit of sending a heart instead of picking up the phone, "
         "and I suspect that, over time, we end up knowing what everyone had for lunch but not how they're "
         "actually doing."),
    ]},
    {"name": "C1 fluent, with grammar slips", "level": "C1", "repeats": 4, "reader": (4, 4, 4), "talks": [
        ("question", 45,
         "Um, honestly I'm the kind of person who can't sit still, so my free time is never really free. I've "
         "been doing pottery for about a year now, and I'm terrible at it, but that's kind of the point, you "
         "know? At work everything have to be perfect, and there I can just make a ugly bowl and laugh about "
         "it. My mum pretends to love them all, and she keeps "
         "them on the shelf where nobody can really see them."),
        ("picture", 45,
         "So we've got three ladies in what looks like a restaurant kitchen, and I'm guessing they're in the "
         "middle of a busy shift, because there's steam all over the place. The one on the right noticed the "
         "camera and she is making a peace sign, which is cute. They seems to get along really well, or at "
         "least that's the impression I get. I used to work in a place like that, so I know how "
         "loud it can be."),
    ]},
    {"name": "B2 at a natural pace", "level": "B2", "repeats": 3, "reader": (4, 4, 4), "talks": [
        ("question", 45,
         "I like to spend my free time with my family, because during the week I don't see them a lot. We "
         "usually go to a park or we have dinner together, and we talk about what happened in the week. I also "
         "like photography. I bought a camera two years ago and I take pictures of old buildings, because I "
         "think they tell us a lot about the past."),
        ("picture", 45,
         "In the picture I can see a covered market with fruit and vegetables on both sides. There are many "
         "people walking in the middle, and there is a woman who is holding her child's hand. I think it's the "
         "weekend because it looks crowded. The market is clean and well organized, and the vegetables look "
         "fresh, so I would like to buy my food there."),
    ]},
]


def items_of(sample):
    """The sample as scoring.score_test and analyse.ask_ai read a test."""
    from app.placement.bank import BANK
    ask = {"question": "What do you like to do in your free time, and why?",
           "picture": "Look at the picture. What can you see, and what is happening?",
           "talk": "Is it better to work from home or in an office? Tell me why."}
    lines = [t for t in BANK["repeat"] if t["id"].endswith("-1")]
    return ([{"type": k, "lv": "", "transcript": x, "seconds": s, "prompt": ask[k]} for k, s, x in sample["talks"]]
            + [{"type": "repeat", "lv": t["lv"], "transcript": t["prompt"] if n < sample["repeats"] else "", "seconds": 8,
                "prompt": t["prompt"]} for n, t in enumerate(lines)])

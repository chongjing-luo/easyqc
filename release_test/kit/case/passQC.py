cols = ["headmotion", "skullstrip", "fsrecon",
        "coregistrationHCP.rater1.score1", "checkSFC.rater1.score1"]
scores = df[cols].apply(pd.to_numeric, errors="coerce")
done = (df["mod"] == "func") & scores.notna().all(axis=1)
df["passQC"] = (scores >= 2).all(axis=1).where(done)
